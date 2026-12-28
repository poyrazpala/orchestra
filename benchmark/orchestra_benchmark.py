"""Pure benchmark optimizer, adapter contracts, and atomic benchmark store."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from typing import Any, Mapping, Protocol, Sequence
import uuid

from benchmark.orchestra_benchmark_cases import (
    BENCHMARK_ROLES,
    BenchmarkCase,
    SUITE_VERSION,
    list_case_ids,
    rename_role,
)


SCHEMA_VERSION = "2.0"
# Sets that `orchestra-hard publish` made. They have a rule of their own.
HARD_SUITE_VERSION = "hard-1"
DEFAULT_STORE_FILENAME = "benchmark-results.json"

PROVIDERS: tuple[str, ...] = ("codex", "antigravity", "claude", "opencode")
MAX_CANDIDATES_PER_ROLE = 3
MIN_PASS_COUNT = 2
LEGACY_PROFILES = ("quality", "token_savings", "economic")
PROFILE_NAMES = (*LEGACY_PROFILES, "optimized")
TOOL_ROLES = ("research", "image_generation", "computer_use", "sound_engineer", "video_engineer")
OPTIMIZED_ROLES = (*BENCHMARK_ROLES, *TOOL_ROLES)

VALID_EFFORTS_COMMON: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")
VALID_EFFORTS_CODEX: tuple[str, ...] = (
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "ultra",
    "persistent",
)

FORBIDDEN_STORE_FILENAMES: frozenset[str] = frozenset(
    {
        "orchestra-role-models.json",
        "agy-orchestra.json",
        "role-models.json",
        "orchestra-plan.json",
        "config.toml",
    }
)

_MODEL_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]*")
_OPENCODE_MODEL_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/#-]*")
_ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class BenchmarkValidationError(ValueError):
    """Raised when benchmark inputs, candidates, or metrics are invalid."""


class ProviderLimitError(RuntimeError):
    """Raised when a provider refuses a call because the user's quota is spent."""


class BenchmarkStoreError(RuntimeError):
    """Raised when benchmark store validation, reading, or atomic saving fails."""


@dataclass(frozen=True, slots=True)
class CandidateSpec:
    """Validated role candidate (provider, model, optional effort)."""

    provider: str
    model: str
    effort: str | None = None

    @property
    def candidate_id(self) -> str:
        return f"{self.provider}:{self.model}:{self.effort or '-'}"

    def to_assignment(self) -> dict[str, str]:
        """Return the flat Orchestra role-assignment dict."""
        data = {"provider": self.provider, "model": self.model}
        if self.effort is not None:
            data["effort"] = self.effort
        return data


@dataclass(frozen=True, slots=True)
class RawTrialResponse:
    """Output contract returned by a future provider adapter for one fixture."""

    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cost_usd: float | None = None
    latency_ms: int | None = None
    tokens_verified: bool = False
    cost_verified: bool = False
    error: str | None = None


class BenchmarkRunnerAdapter(Protocol):
    """Minimal adapter protocol for future provider/CLI execution."""

    def run_case(
        self,
        role: str,
        candidate: CandidateSpec,
        case: BenchmarkCase,
    ) -> RawTrialResponse: ...


@dataclass(frozen=True, slots=True)
class TrialMetric:
    """Normalized trial result; unverified zero telemetry counts as unknown (None)."""

    case_id: str
    passed: bool
    reason: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cost_usd: float | None = None
    latency_ms: int | None = None
    tokens_verified: bool = False
    cost_verified: bool = False
    error: str | None = None

    @property
    def effective_total_tokens(self) -> int | None:
        if self.total_tokens is None or (self.total_tokens == 0 and not self.tokens_verified):
            return None
        return self.total_tokens

    @property
    def effective_cost_usd(self) -> float | None:
        if self.cost_usd is None or (self.cost_usd == 0.0 and not self.cost_verified):
            return None
        return self.cost_usd

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "passed": self.passed,
            "reason": self.reason,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cost_usd": self.cost_usd,
            "latency_ms": self.latency_ms,
            "tokens_verified": self.tokens_verified,
            "cost_verified": self.cost_verified,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class CandidateResult:
    """Aggregated trial outcomes for one candidate in one role."""

    role: str
    candidate: CandidateSpec
    trials: tuple[TrialMetric, ...]

    @property
    def pass_count(self) -> int:
        return sum(1 for trial in self.trials if trial.passed)

    @property
    def eligible(self) -> bool:
        return self.pass_count >= MIN_PASS_COUNT

    @property
    def known_total_tokens(self) -> int | None:
        vals = [t.effective_total_tokens for t in self.trials]
        return sum(vals) if vals and all(v is not None for v in vals) else None

    @property
    def known_cost_usd(self) -> float | None:
        vals = [t.effective_cost_usd for t in self.trials]
        return round(sum(vals), 10) if vals and all(v is not None for v in vals) else None

    @property
    def known_latency_ms(self) -> int | None:
        vals = [t.latency_ms for t in self.trials]
        return sum(vals) if vals and all(v is not None for v in vals) else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "candidate": self.candidate.to_assignment(),
            "trials": [trial.to_dict() for trial in self.trials],
        }


@dataclass(frozen=True, slots=True)
class OptimizationResult:
    """Selected flat role assignments and omitted roles for all three profiles."""

    profiles: dict[str, dict[str, dict[str, str]]]
    omitted_roles: dict[str, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class BenchmarkRun:
    """Persisted benchmark run record."""

    run_id: str
    created_at: str
    suite_version: str
    schema_version: str
    catalog_fingerprint: str
    results: tuple[CandidateResult, ...]
    profiles: dict[str, dict[str, dict[str, str]]]
    omitted_roles: dict[str, tuple[str, ...]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "suite_version": self.suite_version,
            "run_id": self.run_id,
            "created_at": self.created_at,
            "catalog_fingerprint": self.catalog_fingerprint,
            "results": [item.to_dict() for item in self.results],
            "profiles": {
                profile: {role: dict(dto) for role, dto in assignments.items()}
                for profile, assignments in self.profiles.items()
            },
            "omitted_roles": {
                profile: list(roles) for profile, roles in self.omitted_roles.items()
            },
        }


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise BenchmarkValidationError(message)


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _opt_non_neg_int(value: Any, label: str) -> int | None:
    if value is None:
        return None
    _require(type(value) is int and value >= 0, f"{label} must be a non-negative int or null.")
    return value


def _opt_non_neg_float(value: Any, label: str) -> float | None:
    if value is None:
        return None
    _require(type(value) in (int, float), f"{label} must be a number or null.")
    number = float(value)
    _require(math.isfinite(number) and number >= 0.0, f"{label} must be finite and >= 0.")
    return number


def validate_role(role: str) -> str:
    """Validate that a role belongs to the benchmark role set."""
    _require(isinstance(role, str) and role in BENCHMARK_ROLES, f"Invalid role: {role!r}.")
    return role


def validate_candidate(
    role: str,
    candidate: CandidateSpec | Mapping[str, Any],
) -> CandidateSpec:
    """Validate one candidate against provider, model, and effort rules."""
    return _validate_assignment(validate_role(role), candidate)


def _validate_assignment(
    valid_role: str,
    candidate: CandidateSpec | Mapping[str, Any],
) -> CandidateSpec:
    if isinstance(candidate, CandidateSpec):
        raw: dict[str, Any] = candidate.to_assignment()
    elif isinstance(candidate, Mapping):
        raw = dict(candidate)
    else:
        raise BenchmarkValidationError(f"{valid_role} candidate must be a mapping.")

    extras = set(raw.keys()) - {"provider", "model", "effort"}
    _require(not extras, f"{valid_role} candidate has unknown fields: {sorted(extras)}.")

    provider = raw.get("provider")
    _require(isinstance(provider, str) and provider in PROVIDERS, f"Invalid provider: {provider!r}.")

    model = raw.get("model")
    _require(isinstance(model, str) and bool(model), f"{valid_role} model id is required.")
    if provider == "antigravity":
        valid_model = model.isprintable() and model == model.strip()
    elif provider == "opencode":
        valid_model = bool(_OPENCODE_MODEL_ID_RE.fullmatch(model))
    else:
        valid_model = bool(_MODEL_ID_RE.fullmatch(model))
    _require(valid_model, f"Invalid model id for {provider}: {model!r}.")

    effort = raw.get("effort")
    if effort is not None:
        _require(isinstance(effort, str), f"{valid_role} effort must be str or null.")
        _require(provider != "opencode", "OpenCode does not support effort.")
        allowed = VALID_EFFORTS_CODEX if provider == "codex" else VALID_EFFORTS_COMMON
        _require(effort in allowed, f"Invalid effort for {provider}: {effort!r}.")

    _require(
        provider != "opencode" or valid_role == "execution",
        f"OpenCode is only allowed for execution, not {valid_role}.",
    )
    return CandidateSpec(provider=provider, model=model, effort=effort)


def validate_candidates_by_role(
    candidates_by_role: Mapping[str, Sequence[CandidateSpec | Mapping[str, Any]]],
) -> dict[str, tuple[CandidateSpec, ...]]:
    """Validate candidate lists across roles (max 3 unique per role)."""
    _require(isinstance(candidates_by_role, Mapping), "candidates_by_role must be a mapping.")
    validated: dict[str, tuple[CandidateSpec, ...]] = {}
    for role, raw_items in candidates_by_role.items():
        valid_role = validate_role(role)
        _require(
            isinstance(raw_items, Sequence) and not isinstance(raw_items, (str, bytes)),
            f"{valid_role} candidates must be a sequence.",
        )
        _require(
            len(raw_items) <= MAX_CANDIDATES_PER_ROLE,
            f"{valid_role} accepts at most {MAX_CANDIDATES_PER_ROLE} candidates.",
        )
        seen: set[str] = set()
        specs: list[CandidateSpec] = []
        for item in raw_items:
            spec = validate_candidate(valid_role, item)
            _require(spec.candidate_id not in seen, f"Duplicate candidate: {spec.candidate_id}.")
            seen.add(spec.candidate_id)
            specs.append(spec)
        validated[valid_role] = tuple(specs)
    return validated


def validate_flat_assignments(
    assignments: Mapping[str, Any],
    *,
    allowed_roles: Sequence[str] = BENCHMARK_ROLES,
) -> dict[str, dict[str, str]]:
    """Validate flat Orchestra role assignments (effort omitted when absent)."""
    _require(isinstance(assignments, Mapping), "assignments must be an object.")
    normalized: dict[str, dict[str, str]] = {}
    for role, selection in assignments.items():
        _require(role in allowed_roles, f"Invalid role: {role!r}.")
        _require(isinstance(selection, Mapping), f"{role} assignment must be an object.")
        _require(
            not ("effort" in selection and selection["effort"] is None),
            f"{role} flat assignment must omit effort instead of null.",
        )
        normalized[role] = _validate_assignment(role, selection).to_assignment()
    return normalized


def normalize_trial_metric(metric: TrialMetric | Mapping[str, Any]) -> TrialMetric:
    """Validate and normalize one trial metric (unverified zero becomes None)."""
    raw = metric.to_dict() if isinstance(metric, TrialMetric) else dict(metric) if isinstance(metric, Mapping) else None
    _require(raw is not None, "Trial metric must be a TrialMetric or mapping.")

    case_id = raw.get("case_id")
    _require(_is_non_empty_str(case_id), "Trial case_id must be a non-empty string.")
    passed = raw.get("passed")
    _require(type(passed) is bool, f"{case_id}.passed must be bool.")
    reason = raw.get("reason", "")
    _require(isinstance(reason, str), f"{case_id}.reason must be str.")
    error = raw.get("error")
    _require(error is None or isinstance(error, str), f"{case_id}.error must be str or null.")

    tokens_verified = raw.get("tokens_verified", False)
    cost_verified = raw.get("cost_verified", False)
    _require(type(tokens_verified) is bool, f"{case_id}.tokens_verified must be bool.")
    _require(type(cost_verified) is bool, f"{case_id}.cost_verified must be bool.")

    input_tokens = _opt_non_neg_int(raw.get("input_tokens"), f"{case_id}.input_tokens")
    output_tokens = _opt_non_neg_int(raw.get("output_tokens"), f"{case_id}.output_tokens")
    total_tokens = _opt_non_neg_int(raw.get("total_tokens"), f"{case_id}.total_tokens")
    cost_usd = _opt_non_neg_float(raw.get("cost_usd"), f"{case_id}.cost_usd")
    latency_ms = _opt_non_neg_int(raw.get("latency_ms"), f"{case_id}.latency_ms")

    if (
        "total_tokens" not in raw
        and input_tokens is not None
        and output_tokens is not None
    ):
        total_tokens = input_tokens + output_tokens
    if (
        total_tokens is not None
        and input_tokens is not None
        and output_tokens is not None
        and total_tokens < input_tokens + output_tokens
    ):
        raise BenchmarkValidationError(f"{case_id}.total_tokens < input_tokens + output_tokens.")

    if total_tokens == 0 and not tokens_verified:
        total_tokens = None
        input_tokens = None if input_tokens == 0 else input_tokens
        output_tokens = None if output_tokens == 0 else output_tokens
    if cost_usd == 0.0 and not cost_verified:
        cost_usd = None

    return TrialMetric(
        case_id=str(case_id),
        passed=passed,
        reason=reason,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        tokens_verified=tokens_verified,
        cost_verified=cost_verified,
        error=error,
    )


def build_candidate_result(
    role: str,
    candidate: CandidateSpec | Mapping[str, Any],
    trials: Sequence[TrialMetric | Mapping[str, Any]],
) -> CandidateResult:
    """Validate candidate and trials and return an immutable CandidateResult."""
    valid_role = validate_role(role)
    valid_candidate = validate_candidate(valid_role, candidate)
    _require(
        isinstance(trials, Sequence) and not isinstance(trials, (str, bytes)),
        f"{valid_role}/{valid_candidate.candidate_id} trials must be a sequence.",
    )
    seen: set[str] = set()
    normalized: list[TrialMetric] = []
    for raw_trial in trials:
        trial = normalize_trial_metric(raw_trial)
        _require(trial.case_id not in seen, f"Duplicate trial case_id: {trial.case_id}.")
        seen.add(trial.case_id)
        normalized.append(trial)
    return CandidateResult(role=valid_role, candidate=valid_candidate, trials=tuple(normalized))


def _normalize_raw_results(
    entries: Sequence[tuple[Any, Any, Any]],
) -> tuple[tuple[CandidateResult, ...], dict[str, list[CandidateResult]]]:
    grouped: dict[str, list[CandidateResult]] = {role: [] for role in BENCHMARK_ROLES}
    seen_per_role: dict[str, set[str]] = {role: set() for role in BENCHMARK_ROLES}
    normalized: list[CandidateResult] = []
    for role, candidate, trials in entries:
        valid = build_candidate_result(role, candidate, trials)
        role_seen = seen_per_role[valid.role]
        _require(
            valid.candidate.candidate_id not in role_seen,
            f"Duplicate candidate result for {valid.role}: {valid.candidate.candidate_id}.",
        )
        role_seen.add(valid.candidate.candidate_id)
        grouped[valid.role].append(valid)
        normalized.append(valid)
    return tuple(normalized), grouped


def _normalize_results(
    results: Sequence[CandidateResult],
) -> tuple[tuple[CandidateResult, ...], dict[str, list[CandidateResult]]]:
    for entry in results:
        _require(isinstance(entry, CandidateResult), "results must contain CandidateResult items.")
    return _normalize_raw_results([(e.role, e.candidate, e.trials) for e in results])


def _rank_key(profile: str, item: CandidateResult) -> tuple[Any, ...]:
    tokens_key = (item.known_total_tokens is None, item.known_total_tokens or 0)
    cost_key = (item.known_cost_usd is None, item.known_cost_usd or 0.0)
    latency_key = (item.known_latency_ms is None, item.known_latency_ms or 0)
    identity_key = (item.candidate.provider, item.candidate.model, item.candidate.effort or "")
    quality_key = -item.pass_count
    if profile == "quality":
        return (quality_key, latency_key, cost_key, tokens_key, identity_key)
    if profile == "token_savings":
        return (quality_key, tokens_key, cost_key, latency_key, identity_key)
    if profile == "economic":
        return (quality_key, cost_key, tokens_key, latency_key, identity_key)
    raise BenchmarkValidationError(f"Unknown profile: {profile!r}.")


def _latency_key(item: CandidateResult) -> tuple[bool, int, str]:
    latency = item.known_latency_ms
    return (not latency, latency or 0, item.candidate.candidate_id)


def _balanced_winner(pool: Sequence[CandidateResult]) -> CandidateResult:
    """Balance verified time and token counts within a provider, then compare time."""
    best_pass_count = max(item.pass_count for item in pool)
    by_provider: dict[str, list[CandidateResult]] = {}
    for item in pool:
        if item.pass_count == best_pass_count:
            by_provider.setdefault(item.candidate.provider, []).append(item)

    finalists = []
    for candidates in by_provider.values():
        measured = [
            item for item in candidates
            if item.known_latency_ms
            and item.known_total_tokens
            and all(trial.tokens_verified for trial in item.trials)
        ]
        if len(measured) < 2:
            finalists.append(min(measured or candidates, key=_latency_key))
            continue
        fastest = min(item.known_latency_ms for item in measured)
        fewest_tokens = min(item.known_total_tokens for item in measured)
        finalists.append(min(
            measured,
            key=lambda item: (
                -(fastest / item.known_latency_ms + fewest_tokens / item.known_total_tokens),
                _latency_key(item),
            ),
        ))
    return min(finalists, key=_latency_key)


def _optimize_grouped(grouped: Mapping[str, list[CandidateResult]]) -> OptimizationResult:
    profiles: dict[str, dict[str, dict[str, str]]] = {}
    omitted_roles: dict[str, tuple[str, ...]] = {}
    for profile in PROFILE_NAMES:
        assignments: dict[str, dict[str, str]] = {}
        omitted: list[str] = []
        roles = OPTIMIZED_ROLES if profile == "optimized" else BENCHMARK_ROLES
        for role in roles:
            pool = [item for item in grouped.get(role, ()) if item.eligible]
            # Exclude unknown telemetry BEFORE quality ranking for token/economic profiles.
            if profile == "token_savings":
                pool = [item for item in pool if item.known_total_tokens is not None]
            elif profile == "economic":
                pool = [item for item in pool if item.known_cost_usd is not None]
            elif profile == "optimized" and pool:
                expected_cases = set(list_case_ids(role))
                pool = [item for item in pool if {trial.case_id for trial in item.trials} == expected_cases]
            if not pool:
                omitted.append(role)
                continue
            winner = (
                _balanced_winner(pool) if profile == "optimized"
                else min(pool, key=lambda item: _rank_key(profile, item))
            )
            assignments[role] = winner.candidate.to_assignment()
        profiles[profile] = assignments
        omitted_roles[profile] = tuple(omitted)
    return OptimizationResult(profiles=profiles, omitted_roles=omitted_roles)


def optimize_profiles(results: Sequence[CandidateResult]) -> OptimizationResult:
    """Select flat assignment sets from a benchmark's measured candidates."""
    _, grouped = _normalize_results(results)
    return _optimize_grouped(grouped)


def refresh_optimized_profile(
    run: BenchmarkRun, *, verified_tool_roles: Mapping[str, Any] | None = None
) -> BenchmarkRun:
    """Recalculate Optimize, preserving the run and any separately verified tool roles."""
    _require(
        run.suite_version != HARD_SUITE_VERSION,
        "These sets come from the hard tasks. Run orchestra-hard publish to make them again.",
    )
    optimized = optimize_profiles(run.results).profiles["optimized"]
    stored_tool_roles = {
        role: item for role, item in run.profiles.get("optimized", {}).items()
        if role in TOOL_ROLES
    }
    tool_roles = stored_tool_roles if verified_tool_roles is None else verified_tool_roles
    optimized.update(validate_flat_assignments(tool_roles, allowed_roles=TOOL_ROLES))
    return replace(
        run,
        profiles={**run.profiles, "optimized": optimized},
        omitted_roles={
            **run.omitted_roles,
            "optimized": tuple(role for role in OPTIMIZED_ROLES if role not in optimized),
        },
    )


def compute_catalog_fingerprint(catalog: Mapping[str, Any]) -> str:
    """Compute a deterministic SHA-256 hex fingerprint for a catalog snapshot."""
    _require(isinstance(catalog, Mapping), "catalog must be a mapping.")
    canonical = json.dumps(catalog, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def create_benchmark_run(
    results: Sequence[CandidateResult],
    catalog_fingerprint: str,
    *,
    run_id: str | None = None,
    created_at: str | None = None,
    suite_version: str = SUITE_VERSION,
) -> BenchmarkRun:
    """Run the optimizer and assemble a validated BenchmarkRun record."""
    _require(
        isinstance(catalog_fingerprint, str) and bool(_SHA256_RE.fullmatch(catalog_fingerprint)),
        "catalog_fingerprint must be a 64-char lowercase SHA-256 hex string.",
    )
    resolved_run_id = run_id if run_id is not None else uuid.uuid4().hex
    _require(_is_non_empty_str(resolved_run_id), "run_id must be a non-empty string.")
    resolved_created_at = (
        created_at
        if created_at is not None
        else datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )
    _require(
        isinstance(resolved_created_at, str) and bool(_ISO_UTC_RE.fullmatch(resolved_created_at)),
        "created_at must be ISO-8601 UTC.",
    )
    _require(_is_non_empty_str(suite_version), "suite_version must be a non-empty string.")

    normalized_results, grouped = _normalize_results(results)
    optimized = _optimize_grouped(grouped)
    return BenchmarkRun(
        run_id=resolved_run_id,
        created_at=resolved_created_at,
        suite_version=suite_version,
        schema_version=SCHEMA_VERSION,
        catalog_fingerprint=catalog_fingerprint,
        results=normalized_results,
        profiles=optimized.profiles,
        omitted_roles=optimized.omitted_roles,
    )


def _guard_store_path(path: str | Path) -> Path:
    raw = Path(path).expanduser()
    if raw.name != DEFAULT_STORE_FILENAME:
        raise BenchmarkStoreError(
            f"Benchmark store only allows filename {DEFAULT_STORE_FILENAME!r}: {raw.name!r}."
        )
    if raw.is_symlink():
        raise BenchmarkStoreError(f"Benchmark store rejects symlink target: {raw}.")
    resolved = raw.resolve(strict=False)
    if resolved.name != DEFAULT_STORE_FILENAME or resolved.name in FORBIDDEN_STORE_FILENAMES:
        raise BenchmarkStoreError(f"Unsafe benchmark store target: {resolved}.")
    if raw.parent.exists() and raw.parent.resolve(strict=False) != resolved.parent:
        raise BenchmarkStoreError(f"Benchmark store target escapes parent directory: {raw}.")
    if resolved.is_dir():
        raise BenchmarkStoreError(f"Benchmark store target cannot be a directory: {resolved}.")
    return resolved


def default_benchmark_store_path(override: str | Path | None = None) -> Path:
    """Return the validated fixed benchmark store path without modifying directories."""
    if override is not None:
        return _guard_store_path(override)
    home = Path(os.environ.get("ORCHESTRA_HOME") or (Path.home() / ".orchestra")).expanduser()
    return _guard_store_path(home / DEFAULT_STORE_FILENAME)


def _validate_run_dict(data: Any) -> BenchmarkRun:
    if not isinstance(data, dict):
        raise BenchmarkStoreError("Benchmark record must be a JSON object.")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise BenchmarkStoreError(f"Unsupported schema_version: {data.get('schema_version')!r}.")

    try:
        suite_version = data.get("suite_version")
        run_id = data.get("run_id")
        created_at = data.get("created_at")
        fingerprint = data.get("catalog_fingerprint")
        raw_results = data.get("results")
        raw_profiles = data.get("profiles")
        raw_omitted = data.get("omitted_roles")

        _require(_is_non_empty_str(suite_version), "invalid suite_version.")
        _require(_is_non_empty_str(run_id), "invalid run_id.")
        _require(
            isinstance(created_at, str) and bool(_ISO_UTC_RE.fullmatch(created_at)),
            "invalid created_at.",
        )
        _require(
            isinstance(fingerprint, str) and bool(_SHA256_RE.fullmatch(fingerprint)),
            "invalid catalog_fingerprint.",
        )
        _require(isinstance(raw_results, list), "results must be a list.")
        _require(isinstance(raw_profiles, dict), "profiles must be an object.")
        _require(isinstance(raw_omitted, dict), "omitted_roles must be an object.")

        raw_entries = []
        for item in raw_results:
            _require(isinstance(item, dict), "each result must be an object.")
            raw_entries.append((item.get("role"), item.get("candidate"), item.get("trials")))
        results, _ = _normalize_raw_results(raw_entries)

        profile_names = tuple(p for p in PROFILE_NAMES if p in raw_profiles)
        _require(
            set(raw_profiles) in (set(LEGACY_PROFILES), set(PROFILE_NAMES)),
            f"profiles keys must be {LEGACY_PROFILES} or {PROFILE_NAMES}.",
        )
        profiles = {
            p: validate_flat_assignments(
                raw_profiles[p],
                allowed_roles=OPTIMIZED_ROLES if p == "optimized" else BENCHMARK_ROLES,
            )
            for p in profile_names
        }

        _require(set(raw_omitted) == set(raw_profiles), "omitted_roles keys must match profiles.")
        omitted_roles: dict[str, tuple[str, ...]] = {}
        for p in profile_names:
            roles = raw_omitted[p]
            _require(isinstance(roles, list), f"omitted_roles.{p} must be a list.")
            allowed_roles = OPTIMIZED_ROLES if p == "optimized" else BENCHMARK_ROLES
            _require(all(role in allowed_roles for role in roles), f"Invalid omitted role in {p}.")
            omitted_roles[p] = tuple(roles)
    except BenchmarkValidationError as exc:
        raise BenchmarkStoreError(f"Corrupt benchmark record: {exc}") from exc

    return BenchmarkRun(
        run_id=str(run_id),
        created_at=str(created_at),
        suite_version=str(suite_version),
        schema_version=SCHEMA_VERSION,
        catalog_fingerprint=str(fingerprint),
        results=results,
        profiles=profiles,
        omitted_roles=omitted_roles,
    )


def _fsync_directory(directory: Path) -> None:
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.EBADF, errno.EROFS):
            raise
    finally:
        os.close(dir_fd)


def save_benchmark_run(path: str | Path, run: BenchmarkRun) -> Path:
    """Persist a BenchmarkRun atomically to the fixed, non-symlink benchmark file."""
    raw_target = Path(path).expanduser()
    target = _guard_store_path(raw_target)
    if not isinstance(run, BenchmarkRun):
        raise BenchmarkStoreError("run must be a BenchmarkRun.")

    payload = run.to_dict()
    _validate_run_dict(payload)
    encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{DEFAULT_STORE_FILENAME}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        if raw_target.is_symlink():
            raise BenchmarkStoreError(f"Benchmark store rejects symlink target: {raw_target}.")
        os.replace(temporary, target)
        temporary = None
        _fsync_directory(target.parent)
    except OSError as exc:
        raise BenchmarkStoreError(f"Failed to save benchmark record: {exc}") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target


def load_benchmark_run(path: str | Path) -> BenchmarkRun:
    """Read and validate a persisted BenchmarkRun without following symlinks."""
    target = _guard_store_path(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(target, flags)
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            raw_text = handle.read()
    except OSError as exc:
        raise BenchmarkStoreError(f"Failed to read benchmark record: {exc}") from exc
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise BenchmarkStoreError(f"Benchmark record is invalid JSON: {exc}") from exc
    return _validate_run_dict(rename_role(data))
