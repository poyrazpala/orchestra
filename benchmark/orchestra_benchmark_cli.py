"""Offline-safe CLI runner for Orchestra Stage 1C benchmarks."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import inspect
import json
import math
from pathlib import Path
import re
import sys
import time
from typing import Any

from core import providers
from benchmark.orchestra_benchmark import (
    HARD_SUITE_VERSION,
    BenchmarkRun,
    BenchmarkStoreError,
    BenchmarkValidationError,
    CandidateResult,
    CandidateSpec,
    OPTIMIZED_ROLES,
    PROVIDERS,
    PROFILE_NAMES,
    ProviderLimitError,
    RawTrialResponse,
    TrialMetric,
    compute_catalog_fingerprint,
    create_benchmark_run,
    default_benchmark_store_path,
    load_benchmark_run,
    normalize_trial_metric,
    refresh_optimized_profile,
    save_benchmark_run,
    validate_candidate,
    validate_candidates_by_role,
)
from benchmark.orchestra_benchmark_cases import BENCHMARK_ROLES, evaluate_case, get_cases_for_role
from benchmark.orchestra_benchmark_providers import (
    DEFAULT_TIMEOUT_SECONDS,
    ProviderBenchmarkAdapter,
    validate_candidate_in_catalog,
)


MAX_TOTAL_DEADLINE_SECONDS = 900.0
MAX_CALL_TIMEOUT_SECONDS = float(DEFAULT_TIMEOUT_SECONDS)

COST_SOURCE_NOTE = (
    "USD is direct verified provider cost or an estimate from explicit user USD unit rates "
    "with measured separate input/output tokens (not subscription cost); otherwise null."
)

_PROVIDER_ERROR_RE = re.compile(
    r"^(?:codex|antigravity|claude|opencode) (?:"
    r"failed to start|"
    r"timed out|"
    r"exited with code -?\d+|"
    r"reported turn failure|"
    r"output message missing|"
    r"produced empty output|"
    r"returned invalid JSON|"
    r"reported an error|"
    r"failed \(exit=(?:-?\d+|None), status=[A-Za-z0-9_-]{1,32}\)"
    r")$"
)


class BenchmarkCLIError(RuntimeError):
    """Raised on CLI input, preflight, catalog, or run-level failure."""


class BenchmarkDeadlineError(BenchmarkCLIError):
    """Raised when the monotonic total benchmark deadline is reached."""


@dataclass(frozen=True, slots=True)
class ModelRate:
    """Explicit user-supplied USD unit rate per 1M input/output tokens."""

    input_usd_per_1m: float
    output_usd_per_1m: float


@dataclass(frozen=True, slots=True)
class CatalogCheckResult:
    """Result of comparing saved and current canonical catalog fingerprints."""

    matched: bool
    saved_fingerprint: str
    current_fingerprint: str
    providers: tuple[str, ...]


def _load_json_object(path: str | Path, label: str) -> dict[str, Any]:
    target = Path(path).expanduser()
    try:
        raw_text = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise BenchmarkCLIError(f"Failed to read {label}: {target}") from exc

    def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate key: {key!r}")
            obj[key] = value
        return obj

    try:
        data = json.loads(raw_text, object_pairs_hook=_no_duplicate_keys)
    except ValueError as exc:
        raise BenchmarkCLIError(f"Invalid JSON in {label}: {exc}") from exc
    if not isinstance(data, dict):
        raise BenchmarkCLIError(f"{label} must be a JSON object.")
    return data


def _require_non_neg_number(value: Any, label: str) -> float:
    if type(value) not in (int, float):
        raise BenchmarkValidationError(f"{label} must be a finite number >= 0.")
    number = float(value)
    if not math.isfinite(number) or number < 0.0:
        raise BenchmarkValidationError(f"{label} must be a finite number >= 0.")
    return number


def validate_candidates_input(raw: Mapping[str, Any]) -> dict[str, tuple[CandidateSpec, ...]]:
    """Validate explicit role -> candidates mapping for a benchmark run."""
    validated = validate_candidates_by_role(raw)
    if not validated:
        raise BenchmarkValidationError("candidates input must specify at least one role.")
    for role, specs in validated.items():
        if not specs:
            raise BenchmarkValidationError(f"{role} must list at least one candidate.")
    return validated


def load_candidates_file(path: str | Path) -> dict[str, tuple[CandidateSpec, ...]]:
    """Read and validate candidates.json."""
    return validate_candidates_input(_load_json_object(path, "candidates file"))


def validate_rates(raw: Mapping[str, Any]) -> dict[str, ModelRate]:
    """Validate optional explicit USD unit-rate table (no bare billing claims)."""
    if not isinstance(raw, Mapping):
        raise BenchmarkValidationError("rates input must be a JSON object.")
    if set(raw.keys()) != {"currency", "models"}:
        raise BenchmarkValidationError(
            "rates JSON must contain only 'currency' and 'models' fields."
        )
    if raw.get("currency") != "USD":
        raise BenchmarkValidationError("rates currency must be explicitly 'USD'.")
    models = raw.get("models")
    if not isinstance(models, Mapping):
        raise BenchmarkValidationError("rates.models must be a JSON object.")

    parsed: dict[str, ModelRate] = {}
    for key, entry in models.items():
        if not isinstance(key, str) or ":" not in key:
            raise BenchmarkValidationError(
                f"rates model key must be '<provider>:<model>': {key!r}."
            )
        provider, model = key.split(":", 1)
        validate_candidate("execution", {"provider": provider, "model": model})
        if not isinstance(entry, Mapping):
            raise BenchmarkValidationError(f"rates entry for {key!r} must be an object.")
        if set(entry.keys()) != {"input_usd_per_1m", "output_usd_per_1m"}:
            raise BenchmarkValidationError(
                f"rates entry for {key!r} must contain only "
                "'input_usd_per_1m' and 'output_usd_per_1m'."
            )
        parsed[key] = ModelRate(
            input_usd_per_1m=_require_non_neg_number(
                entry["input_usd_per_1m"], f"rates.{key}.input_usd_per_1m"
            ),
            output_usd_per_1m=_require_non_neg_number(
                entry["output_usd_per_1m"], f"rates.{key}.output_usd_per_1m"
            ),
        )
    return parsed


def load_rates_file(path: str | Path) -> dict[str, ModelRate]:
    """Read and validate an optional explicit USD rates JSON file."""
    return validate_rates(_load_json_object(path, "rates file"))


def canonicalize_catalog(
    provider: str,
    options: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Normalize and sort one provider catalog snapshot for stable fingerprinting."""
    if not isinstance(options, Sequence) or isinstance(options, (str, bytes)):
        raise BenchmarkValidationError(f"{provider} catalog must be a sequence of entries.")
    rows: list[dict[str, Any]] = []
    for entry in options:
        if not isinstance(entry, Mapping):
            raise BenchmarkValidationError(f"{provider} catalog entry must be a mapping.")
        model = entry.get("model")
        if not isinstance(model, str) or not model.strip():
            raise BenchmarkValidationError(f"{provider} catalog entry has invalid model id.")
        raw_efforts = entry.get("efforts", [])
        if not isinstance(raw_efforts, (list, tuple)) or not all(
            isinstance(item, str) and item for item in raw_efforts
        ):
            raise BenchmarkValidationError(
                f"{provider} catalog entry for {model!r} has invalid efforts."
            )
        rows.append({"model": model, "efforts": sorted(dict.fromkeys(raw_efforts))})
    rows.sort(key=lambda item: (item["model"], tuple(item["efforts"])))
    return rows


def snapshot_catalogs(
    needed_providers: Sequence[str],
    catalog_loader: Callable[[str], Sequence[Mapping[str, Any]]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Fetch each needed provider catalog once in canonical order."""
    loader = catalog_loader if catalog_loader is not None else providers.model_options
    ordered = [p for p in PROVIDERS if p in needed_providers]
    snapshot: dict[str, list[dict[str, Any]]] = {}
    for provider in ordered:
        try:
            raw_options = loader(provider)
        except Exception as exc:
            raise BenchmarkCLIError(f"Failed to load {provider} catalog: {exc}") from exc
        snapshot[provider] = canonicalize_catalog(provider, raw_options)
    return snapshot


def _sanitize_error(error: str | None) -> str | None:
    if error is None:
        return None
    if isinstance(error, str) and _PROVIDER_ERROR_RE.fullmatch(error):
        return error
    return "provider_error"


def _sanitize_failure_reason(reason: str) -> str:
    if reason == "empty JSON response":
        return "empty_json"
    if reason.startswith("invalid JSON"):
        return "invalid_json"
    if reason == "JSON root must be an object":
        return "json_root_not_object"
    if reason == "JSON mismatch":
        return "json_mismatch"
    if reason.startswith("expected "):
        return "text_mismatch"
    return "evaluation_failed"


def _resolve_cost_usd(
    candidate: CandidateSpec,
    raw: RawTrialResponse,
    rates: Mapping[str, ModelRate],
) -> tuple[float | None, bool]:
    if raw.cost_verified and raw.cost_usd is not None:
        return float(raw.cost_usd), True
    rate = rates.get(f"{candidate.provider}:{candidate.model}")
    if (
        rate is not None
        and raw.input_tokens is not None
        and raw.output_tokens is not None
        and (raw.tokens_verified or raw.input_tokens > 0 or raw.output_tokens > 0)
    ):
        estimated = (
            raw.input_tokens * rate.input_usd_per_1m
            + raw.output_tokens * rate.output_usd_per_1m
        ) / 1_000_000.0
        return round(estimated, 10), False
    return None, False


def response_to_trial_metric(
    case: Any,
    candidate: CandidateSpec,
    raw: RawTrialResponse,
    rates: Mapping[str, ModelRate],
) -> TrialMetric:
    """Convert RawTrialResponse to normalized TrialMetric while preserving nulls."""
    if not isinstance(raw, RawTrialResponse):
        raise BenchmarkValidationError("adapter returned non-RawTrialResponse object.")

    cost_usd, cost_verified = _resolve_cost_usd(candidate, raw, rates)
    if raw.error is not None:
        return normalize_trial_metric(
            TrialMetric(
                case_id=case.case_id,
                passed=False,
                reason="provider_error",
                input_tokens=raw.input_tokens,
                output_tokens=raw.output_tokens,
                total_tokens=raw.total_tokens,
                cost_usd=cost_usd,
                latency_ms=raw.latency_ms,
                tokens_verified=raw.tokens_verified,
                cost_verified=cost_verified,
                error=_sanitize_error(raw.error),
            )
        )

    passed, eval_reason = evaluate_case(case, raw.text)
    reason = "ok" if passed else _sanitize_failure_reason(eval_reason)
    return normalize_trial_metric(
        TrialMetric(
            case_id=case.case_id,
            passed=passed,
            reason=reason,
            input_tokens=raw.input_tokens,
            output_tokens=raw.output_tokens,
            total_tokens=raw.total_tokens,
            cost_usd=cost_usd,
            latency_ms=raw.latency_ms,
            tokens_verified=raw.tokens_verified,
            cost_verified=cost_verified,
            error=None,
        )
    )


def _accepts_timeout_kwarg(run_case_fn: Callable[..., Any]) -> bool:
    try:
        sig = inspect.signature(run_case_fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind is inspect.Parameter.VAR_KEYWORD:
            return True
        if param.name == "timeout_seconds" and param.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ):
            return True
    return False


def _validate_budget(value: float, limit: float, label: str) -> float:
    if type(value) not in (int, float):
        raise BenchmarkValidationError(f"{label} must be a positive finite number.")
    number = float(value)
    if not math.isfinite(number) or number <= 0.0 or number > limit:
        raise BenchmarkValidationError(f"{label} must be in (0, {limit}].")
    return number


def run_benchmark(
    candidates_by_role: Mapping[str, Sequence[CandidateSpec | Mapping[str, Any]]],
    *,
    rates: Mapping[str, ModelRate] | None = None,
    store_path: str | Path | None = None,
    catalog_loader: Callable[[str], Sequence[Mapping[str, Any]]] | None = None,
    adapter: Any | None = None,
    clock: Callable[[], float] = time.monotonic,
    total_deadline_seconds: float = MAX_TOTAL_DEADLINE_SECONDS,
    call_timeout_seconds: float = MAX_CALL_TIMEOUT_SECONDS,
) -> BenchmarkRun:
    """Preflight all candidates against one catalog snapshot, run sequentially, save atomically."""
    validated_roles = validate_candidates_input(candidates_by_role)
    resolved_rates = dict(rates or {})
    total_budget = _validate_budget(
        total_deadline_seconds, MAX_TOTAL_DEADLINE_SECONDS, "total_deadline_seconds"
    )
    per_call_cap = _validate_budget(
        call_timeout_seconds, MAX_CALL_TIMEOUT_SECONDS, "call_timeout_seconds"
    )
    target_path = default_benchmark_store_path(store_path)

    needed_providers = [
        p
        for p in PROVIDERS
        if any(spec.provider == p for specs in validated_roles.values() for spec in specs)
    ]
    snapshot = snapshot_catalogs(needed_providers, catalog_loader=catalog_loader)
    for role in BENCHMARK_ROLES:
        for spec in validated_roles.get(role, ()):
            validate_candidate_in_catalog(spec, snapshot[spec.provider])
    fingerprint = compute_catalog_fingerprint(snapshot)

    runner = (
        adapter
        if adapter is not None
        else ProviderBenchmarkAdapter(
            timeout_seconds=per_call_cap,
            catalog_loader=snapshot.__getitem__,
            clock=clock,
        )
    )
    pass_timeout = _accepts_timeout_kwarg(runner.run_case)

    start = clock()
    deadline = start + total_budget
    candidate_results: list[CandidateResult] = []
    total_trials = 0
    error_trials = 0

    for role in BENCHMARK_ROLES:
        specs = validated_roles.get(role)
        if not specs:
            continue
        cases = get_cases_for_role(role)
        for spec in specs:
            trials: list[TrialMetric] = []
            for case in cases:
                remaining = deadline - clock()
                if remaining <= 0.0:
                    raise BenchmarkDeadlineError(
                        "Total benchmark deadline reached; existing benchmark record preserved."
                    )
                call_timeout = min(per_call_cap, remaining)
                try:
                    if pass_timeout:
                        raw = runner.run_case(role, spec, case, timeout_seconds=call_timeout)
                    else:
                        raw = runner.run_case(role, spec, case)
                except ProviderLimitError:
                    raise
                except Exception:
                    trial = TrialMetric(
                        case_id=case.case_id,
                        passed=False,
                        reason="provider_error",
                        error="adapter_error",
                    )
                else:
                    trial = response_to_trial_metric(case, spec, raw, resolved_rates)
                if clock() >= deadline:
                    raise BenchmarkDeadlineError(
                        "Total benchmark deadline reached; existing benchmark record preserved."
                    )
                total_trials += 1
                if trial.error is not None:
                    error_trials += 1
                trials.append(trial)
            candidate_results.append(
                CandidateResult(role=role, candidate=spec, trials=tuple(trials))
            )

    if total_trials == 0 or error_trials == total_trials:
        raise BenchmarkCLIError(
            "All benchmark trials failed; existing benchmark record preserved."
        )

    run = create_benchmark_run(candidate_results, fingerprint)
    save_benchmark_run(target_path, run)
    return run


def check_catalog(
    *,
    store_path: str | Path | None = None,
    catalog_loader: Callable[[str], Sequence[Mapping[str, Any]]] | None = None,
) -> CatalogCheckResult:
    """Compare current canonical model catalogs against the saved run fingerprint."""
    target_path = default_benchmark_store_path(store_path)
    run = load_benchmark_run(target_path)
    used_providers = tuple(
        p for p in PROVIDERS if any(item.candidate.provider == p for item in run.results)
    )
    snapshot = snapshot_catalogs(used_providers, catalog_loader=catalog_loader)
    current_fingerprint = compute_catalog_fingerprint(snapshot)
    return CatalogCheckResult(
        matched=current_fingerprint == run.catalog_fingerprint,
        saved_fingerprint=run.catalog_fingerprint,
        current_fingerprint=current_fingerprint,
        providers=used_providers,
    )


def _cost_source(item: CandidateResult) -> str:
    if item.known_cost_usd is None:
        return "unknown"
    flags = {trial.cost_verified for trial in item.trials}
    if flags == {True}:
        return "provider"
    if flags == {False}:
        return "estimated_user_rate"
    return "mixed"


def _eligible(run: BenchmarkRun, item: CandidateResult) -> bool:
    # `orchestra-hard publish` stores only models that passed its own entry test.
    return run.suite_version == HARD_SUITE_VERSION or item.eligible


def build_show_dto(run: BenchmarkRun) -> dict[str, Any]:
    """Build compact machine-readable DTO preserving v2.0 profiles and omitted_roles."""
    return {
        "schema_version": run.schema_version,
        "suite_version": run.suite_version,
        "run_id": run.run_id,
        "created_at": run.created_at,
        "catalog_fingerprint": run.catalog_fingerprint,
        "cost_source_note": COST_SOURCE_NOTE,
        "profiles": {
            profile: {role: dict(dto) for role, dto in assignments.items()}
            for profile, assignments in run.profiles.items()
        },
        "omitted_roles": {
            profile: list(roles) for profile, roles in run.omitted_roles.items()
        },
        "summary": [
            {
                "role": item.role,
                "candidate": item.candidate.to_assignment(),
                "pass_count": item.pass_count,
                "total_cases": len(item.trials),
                "eligible": _eligible(run, item),
                "total_tokens": item.known_total_tokens,
                "cost_usd": item.known_cost_usd,
                "cost_source": _cost_source(item),
                "latency_ms": item.known_latency_ms,
                "error_count": sum(1 for trial in item.trials if trial.error is not None),
            }
            for item in run.results
        ],
    }


def _fmt_candidate(assignment: Mapping[str, str]) -> str:
    base = f"{assignment['provider']}:{assignment['model']}"
    effort = assignment.get("effort")
    return f"{base} ({effort})" if effort else base


def format_show_text(run: BenchmarkRun) -> str:
    """Format offline benchmark results as a concise human-readable report."""
    lines = [
        f"run_id: {run.run_id}",
        f"created_at: {run.created_at}",
        f"schema_version: {run.schema_version} suite_version: {run.suite_version}",
        f"catalog_fingerprint: {run.catalog_fingerprint}",
        f"cost_source: {COST_SOURCE_NOTE}",
        "",
        "profiles:",
    ]
    for profile in PROFILE_NAMES:
        if profile not in run.profiles:
            continue
        assignments = run.profiles[profile]
        omitted = run.omitted_roles[profile]
        assigned_text = ", ".join(
            f"{role}={_fmt_candidate(assignments[role])}"
            for role in OPTIMIZED_ROLES
            if role in assignments
        ) or "none"
        omitted_text = ", ".join(omitted) if omitted else "none"
        lines.append(f"  {profile}: {assigned_text} | omitted: {omitted_text}")
    lines.append("")
    lines.append("results:")
    for item in run.results:
        tokens = "null" if item.known_total_tokens is None else str(item.known_total_tokens)
        cost = (
            "null"
            if item.known_cost_usd is None
            else f"{item.known_cost_usd:.6g} ({_cost_source(item)})"
        )
        latency = "null" if item.known_latency_ms is None else f"{item.known_latency_ms}ms"
        errors = sum(1 for trial in item.trials if trial.error is not None)
        lines.append(
            f"  {item.role} {_fmt_candidate(item.candidate.to_assignment())} "
            f"pass={item.pass_count}/{len(item.trials)} eligible={str(_eligible(run, item)).lower()} "
            f"tokens={tokens} cost_usd={cost} latency={latency} errors={errors}"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orchestra-benchmark",
        description=(
            "Run synthetic role benchmarks sequentially against read-only provider CLIs. "
            f"{COST_SOURCE_NOTE}"
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser("run", help="Validate candidates and run the 3-fixture suite.")
    run_cmd.add_argument("candidates", help="Path to JSON file mapping role -> candidate list.")
    run_cmd.add_argument(
        "--rates",
        default=None,
        help=(
            "Optional separate JSON with explicit currency='USD' and per-1M input/output "
            "unit rates for models (not subscription cost)."
        ),
    )

    show_cmd = sub.add_parser("show", help="Show the saved benchmark record offline.")
    show_cmd.add_argument(
        "--json",
        action="store_true",
        help="Emit compact machine-readable DTO preserving profiles schema v2.0.",
    )

    sub.add_parser("optimize", help="Recalculate the saved Optimize set without calling models.")

    sub.add_parser(
        "check-catalog",
        help="Compare current model catalogs against saved fingerprint without modifying sets.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            candidates = load_candidates_file(args.candidates)
            rates = load_rates_file(args.rates) if args.rates is not None else None
            run = run_benchmark(candidates, rates=rates)
            print(format_show_text(run))
            return 0
        if args.command == "show":
            run = load_benchmark_run(default_benchmark_store_path())
            if args.json:
                print(
                    json.dumps(
                        build_show_dto(run),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                )
            else:
                print(format_show_text(run))
            return 0
        if args.command == "optimize":
            path = default_benchmark_store_path()
            run = refresh_optimized_profile(load_benchmark_run(path))
            save_benchmark_run(path, run)
            print(format_show_text(run))
            return 0
        if args.command == "check-catalog":
            result = check_catalog()
            status = "match" if result.matched else "changed"
            print(
                f"catalog: {status} saved={result.saved_fingerprint} "
                f"current={result.current_fingerprint}"
            )
            return 0 if result.matched else 1
    except KeyboardInterrupt:
        print("Interrupted; existing benchmark record preserved.", file=sys.stderr)
        return 130
    except (BenchmarkCLIError, BenchmarkValidationError, BenchmarkStoreError, ProviderLimitError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
