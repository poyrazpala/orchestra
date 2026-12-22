"""Summarize matrix measurements and export finalist sets for /orchestra."""

from collections import defaultdict
import math
from statistics import median

from .orchestra_benchmark import (
    BenchmarkValidationError,
    CandidateResult,
    TrialMetric,
    compute_catalog_fingerprint,
    create_benchmark_run,
)
from .orchestra_benchmark_cases import get_cases_for_role
from .orchestra_benchmark_matrix_cases import get_final_cases


_MIN_FINALIST_PASSES = 14
_FINALIST_TRIALS = 15


def _group_measurements(measurements):
    grouped = defaultdict(list)
    for item in measurements:
        grouped[(item.role, item.candidate)].append(item)
    return grouped


def _median_if_complete(trials, metric):
    values = [metric(trial) for trial in trials]
    return median(values) if values and all(value is not None for value in values) else None


def _int_if_present(value):
    return round(value) if value is not None else None


def _verified(trial, field):
    return getattr(trial, field) if trial.tokens_verified else None


def summarize_measurements(measurements):
    """Keep screening and finalist samples distinct so their medians can be compared."""
    rows = []
    for (role, candidate), items in _group_measurements(measurements).items():
        phases = defaultdict(list)
        for item in items:
            phases["screen" if item.round_index == 0 else "final"].append(item.trial)
        for phase, trials in phases.items():
            times = sorted(trial.latency_ms for trial in trials if trial.latency_ms is not None)
            errors = sum(trial.error is not None for trial in trials)
            rows.append({
                "role": role,
                "candidate": candidate.to_assignment(),
                "phase": phase,
                "trials": len(trials),
                "passes": sum(trial.passed for trial in trials),
                "provider_errors": errors,
                "median_latency_ms": median(times) if times else None,
                "p90_latency_ms": times[math.ceil(0.9 * len(times)) - 1] if times else None,
                "latency_samples": len(times),
                "median_input_tokens": _median_if_complete(
                    trials, lambda trial: trial.input_tokens
                ),
                "median_output_tokens": _median_if_complete(
                    trials, lambda trial: trial.output_tokens
                ),
                "median_total_tokens": _median_if_complete(
                    trials, lambda trial: _verified(trial, "effective_total_tokens")
                ),
                "median_cost_usd": _median_if_complete(
                    trials, lambda trial: trial.effective_cost_usd
                ),
                "cost_verified": all(trial.cost_verified for trial in trials),
            })
    return rows


def _aggregate_case(case_id, trials):
    # The final fixtures are shared by all finalists. Use their repeated samples
    # for resource estimates and the full screen+final sequence for eligibility.
    successful = [trial for trial in trials if trial.passed]
    total_tokens = _int_if_present(_median_if_complete(
        successful, lambda trial: _verified(trial, "effective_total_tokens")
    ))
    cost = _median_if_complete(successful, lambda trial: trial.effective_cost_usd)
    return TrialMetric(
        case_id=case_id,
        passed=len(successful) >= 3,
        reason="matrix_final_median",
        total_tokens=total_tokens,
        cost_usd=cost,
        latency_ms=_int_if_present(
            _median_if_complete(successful, lambda trial: trial.latency_ms)
        ),
        tokens_verified=total_tokens is not None,
        cost_verified=cost is not None and all(trial.cost_verified for trial in successful),
    )


def create_matrix_run(plan, measurements):
    """Project quality-gated finalist medians into the existing panel schema."""
    qualified = defaultdict(list)
    for (role, candidate), items in _group_measurements(measurements).items():
        if len(items) != _FINALIST_TRIALS:
            continue
        passes = sum(item.trial.passed for item in items)
        if passes < _MIN_FINALIST_PASSES:
            continue
        screening_cases = get_cases_for_role(role)
        finalist_cases = get_final_cases(role)
        expected = {(0, case.case_id) for case in screening_cases}
        expected.update(
            (round_index, case.case_id)
            for round_index in range(1, 5)
            for case in finalist_cases
        )
        observed = {(item.round_index, item.trial.case_id) for item in items}
        if observed != expected:
            raise BenchmarkValidationError(f"Incomplete matrix evidence for {role}.")
        final_trials = defaultdict(list)
        for item in items:
            if item.round_index > 0:
                final_trials[item.trial.case_id].append(item.trial)
        trials = tuple(
            _aggregate_case(screen.case_id, final_trials[final.case_id])
            for screen, final in zip(screening_cases, finalist_cases, strict=True)
        )
        qualified[role].append((passes, CandidateResult(role, candidate, trials)))
    results = []
    for candidates in qualified.values():
        highest_passes = max(passes for passes, _ in candidates)
        results.extend(result for passes, result in candidates if passes == highest_passes)
    if not results:
        raise BenchmarkValidationError("No matrix finalist met the 14/15 quality threshold.")
    run_id = "matrix-" + compute_catalog_fingerprint({
        "catalog": plan.catalog_fingerprint,
        "results": [result.to_dict() for result in results],
    })
    providers = {result.candidate.provider for result in results}
    fingerprint = compute_catalog_fingerprint({
        provider: plan.catalog[provider] for provider in providers
    })
    return create_benchmark_run(
        results, fingerprint, run_id=run_id, suite_version="matrix-1"
    )
