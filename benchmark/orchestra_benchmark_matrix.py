"""Plan and run a resumable two-stage model matrix."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import inf
from pathlib import Path
from statistics import median
from typing import Callable, Mapping, Sequence

from .orchestra_benchmark import (
    BenchmarkValidationError,
    CandidateSpec,
    ProviderLimitError,
    TrialMetric,
    compute_catalog_fingerprint,
    normalize_trial_metric,
    validate_candidate,
)
from .orchestra_benchmark_cases import BENCHMARK_ROLES, BenchmarkCase, get_cases_for_role, rename_role
from .orchestra_benchmark_cli import ModelRate, response_to_trial_metric, snapshot_catalogs
from .orchestra_benchmark_matrix_cases import get_final_cases
from .orchestra_benchmark_matrix_checkpoint import load_checkpoint, lock_checkpoint, save_checkpoint
from .orchestra_benchmark_providers import ProviderBenchmarkAdapter, validate_candidate_in_catalog


FINALIST_LIMIT = 3
FINAL_ROUNDS = 4
DEFAULT_MATRIX_TIMEOUT = 180
# Every tool with its own model family. The Claude catalog holds nothing but Claude models.
_MODEL_PREFIXES = {"codex": "gpt-", "antigravity": "gemini-", "claude": ""}


@dataclass(frozen=True, slots=True)
class Measurement:
    role: str
    candidate: CandidateSpec
    round_index: int
    trial: TrialMetric


@dataclass(frozen=True, slots=True)
class MatrixPlan:
    catalog: Mapping[str, list[dict]]
    candidates: tuple[CandidateSpec, ...]
    catalog_fingerprint: str
    screen_calls: int
    max_calls: int


@dataclass(frozen=True, slots=True)
class _Job:
    candidate: CandidateSpec
    case: BenchmarkCase
    round_index: int

    def key(self) -> dict:
        return {
            "role": self.case.role,
            "candidate": self.candidate.to_assignment(),
            "round": self.round_index,
            "case": self.case.case_id,
        }

    def measurement(self, trial: TrialMetric) -> Measurement:
        return Measurement(self.case.role, self.candidate, self.round_index, trial)


def build_plan(catalog_loader: Callable | None = None, only: Sequence[str] = ()) -> MatrixPlan:
    """Plan every model, or those that `only` names as `provider` or `provider:model`."""
    chosen = {}
    for name in only:
        provider, _, model = name.partition(":")
        if provider not in _MODEL_PREFIXES:
            raise BenchmarkValidationError(f"The matrix has no provider {provider!r}.")
        chosen.setdefault(provider, set()).add(model)
    prefixes = {
        provider: prefix for provider, prefix in _MODEL_PREFIXES.items()
        if not only or provider in chosen
    }
    catalog = snapshot_catalogs(tuple(prefixes), catalog_loader=catalog_loader)
    candidates = {}
    for provider, prefix in prefixes.items():
        models = {item["model"] for item in catalog[provider] if item["model"].startswith(prefix)}
        # An empty name stands for the whole provider.
        wanted = chosen.get(provider, {""})
        if unknown := wanted - models - {""}:
            raise BenchmarkValidationError(f"{provider} has no matrix model {min(unknown)!r}.")
        for item in catalog[provider]:
            if item["model"] not in (models if "" in wanted else wanted):
                continue
            for effort in item["efforts"] or [None]:
                candidate = CandidateSpec(provider, item["model"], effort)
                candidate = validate_candidate(BENCHMARK_ROLES[0], candidate)
                validate_candidate_in_catalog(candidate, catalog[provider])
                candidates[candidate] = None
    if not candidates:
        raise BenchmarkValidationError("No GPT, Gemini or Claude candidates are available in the CLI catalogs.")
    count = len(candidates)
    screen_calls = count * sum(len(get_cases_for_role(role)) for role in BENCHMARK_ROLES)
    final_calls = (
        min(FINALIST_LIMIT, count) * FINAL_ROUNDS
        * sum(len(get_final_cases(role)) for role in BENCHMARK_ROLES)
    )
    return MatrixPlan(
        catalog, tuple(candidates), compute_catalog_fingerprint(catalog),
        screen_calls, screen_calls + final_calls,
    )


def _screen_jobs(plan):
    return tuple(
        _Job(candidate, case, 0)
        for role in BENCHMARK_ROLES
        for candidate in plan.candidates
        for case in get_cases_for_role(role)
    )


def _select_finalists(screening):
    grouped = {}
    for item in screening:
        grouped.setdefault(item.candidate, []).append(item.trial)
    quality_groups = {}
    for candidate, trials in grouped.items():
        passes = sum(trial.passed for trial in trials)
        if passes < 2:
            continue
        tokens = [
            trial.effective_total_tokens if trial.tokens_verified else None for trial in trials
        ]
        times = [trial.latency_ms for trial in trials]
        token_score = median(tokens) if all(value is not None for value in tokens) else inf
        time_score = median(times) if all(value is not None for value in times) else inf
        quality_groups.setdefault(passes, []).append((time_score, token_score, candidate))

    winners = []
    for passes in sorted(quality_groups, reverse=True):
        band = quality_groups[passes]
        by_time = sorted(band, key=lambda row: (row[0], row[1], row[2].candidate_id))
        by_tokens = sorted(band, key=lambda row: (row[1], row[0], row[2].candidate_id))
        ordered = list(dict.fromkeys(
            row[2] for pair in zip(by_time, by_tokens, strict=True) for row in pair
        ))
        providers_used = {item.provider for item in winners}
        while ordered and len(winners) < FINALIST_LIMIT:
            chosen = next(
                (item for item in ordered if item.provider not in providers_used), ordered[0]
            )
            ordered.remove(chosen)
            winners.append(chosen)
            providers_used.add(chosen.provider)
    return winners


def _final_jobs(screening):
    return tuple(
        _Job(candidate, case, round_index)
        for role in BENCHMARK_ROLES
        for candidate in _select_finalists(item for item in screening if item.role == role)
        for round_index in range(1, FINAL_ROUNDS + 1)
        for case in get_final_cases(role)
    )


def _read_record(job, record):
    if not isinstance(record, dict) or record.get("job") != job.key():
        raise BenchmarkValidationError("Checkpoint contains an unexpected or duplicate call.")
    trial = normalize_trial_metric(record.get("trial"))
    if trial.case_id != job.case.case_id:
        raise BenchmarkValidationError("Checkpoint case and measurement do not match.")
    return job.measurement(trial)


def _commit(path, state, job, trial):
    state["records"].append({"job": job.key(), "trial": trial.to_dict()})
    state["reserved"] = None
    save_checkpoint(path, state)
    return job.measurement(trial)


def run_matrix(
    plan: MatrixPlan,
    checkpoint_path: str | Path,
    *,
    max_calls: int,
    adapter=None,
    rates: Mapping[str, ModelRate] | None = None,
    timeout_seconds: int = DEFAULT_MATRIX_TIMEOUT,
) -> tuple[Measurement, ...]:
    if type(max_calls) is not int or max_calls < plan.max_calls:
        raise BenchmarkValidationError(f"max_calls must be at least {plan.max_calls}.")
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 900:
        raise BenchmarkValidationError("timeout_seconds must be between 1 and 900.")
    rates = rates or {}
    screen_jobs = _screen_jobs(plan)
    fixture_layout = {
        role: [asdict(case) for case in (*get_cases_for_role(role), *get_final_cases(role))]
        for role in BENCHMARK_ROLES
    }
    header = {
        "version": 1,
        "catalog": plan.catalog_fingerprint,
        "fixtures": compute_catalog_fingerprint(fixture_layout),
        "rates": compute_catalog_fingerprint({key: asdict(rate) for key, rate in rates.items()}),
        "timeout_seconds": timeout_seconds,
    }
    path = Path(checkpoint_path).expanduser()
    with lock_checkpoint(path):
        old_fixtures = compute_catalog_fingerprint(rename_role(fixture_layout, "chief", "chef"))
        state = load_checkpoint(path, header, old_fixtures)
        records = state["records"]
        if len(records) > plan.max_calls:
            raise BenchmarkValidationError("Checkpoint exceeds the planned call budget.")
        screen = [
            _read_record(job, record) for job, record in zip(screen_jobs, records)
        ]
        if len(screen) == len(screen_jobs):
            final_jobs = _final_jobs(screen)
            final_records = records[len(screen_jobs):]
            if len(final_records) > len(final_jobs):
                raise BenchmarkValidationError("Checkpoint has more calls than the finalist plan.")
            final = [_read_record(job, record) for job, record in zip(final_jobs, final_records)]
            pending = final_jobs[len(final):]
        else:
            final = []
            pending = screen_jobs[len(screen):]

        runner = adapter if adapter is not None else ProviderBenchmarkAdapter(
            catalog_loader=plan.catalog.__getitem__, timeout_seconds=timeout_seconds
        )

        def collect(jobs, measurements):
            if state["reserved"] is not None and (
                not jobs or state["reserved"] != jobs[0].key()
            ):
                raise BenchmarkValidationError("Checkpoint has an unexpected call reservation.")
            for job in jobs:
                if len(records) >= min(max_calls, plan.max_calls):
                    raise BenchmarkValidationError("Matrix call budget reached.")
                if state["reserved"] is not None:
                    trial = TrialMetric(
                        job.case.case_id, passed=False, reason="interrupted", error="interrupted"
                    )
                else:
                    state["reserved"] = job.key()
                    save_checkpoint(path, state)
                    try:
                        raw = runner.run_case(
                            job.case.role, job.candidate, job.case, timeout_seconds=timeout_seconds
                        )
                        trial = response_to_trial_metric(job.case, job.candidate, raw, rates)
                    except ProviderLimitError:
                        # Says nothing about the model. The next run starts with this call.
                        state["reserved"] = None
                        save_checkpoint(path, state)
                        raise
                    except Exception:
                        trial = TrialMetric(
                            job.case.case_id, passed=False, reason="provider_error", error="adapter_error"
                        )
                measurements.append(_commit(path, state, job, trial))

        if len(screen) < len(screen_jobs):
            collect(pending, screen)
            pending = _final_jobs(screen)
        collect(pending, final)
        return (*screen, *final)
