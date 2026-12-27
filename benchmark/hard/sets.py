"""Build the four model sets of the /orchestra panel from the hard tasks."""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from math import inf
from statistics import mean

from ..orchestra_benchmark import (
    HARD_SUITE_VERSION,
    OPTIMIZED_ROLES,
    PROFILE_NAMES,
    BenchmarkRun,
    BenchmarkValidationError,
    CandidateResult,
    CandidateSpec,
    TrialMetric,
    build_candidate_result,
    compute_catalog_fingerprint,
    create_benchmark_run,
)
from ..orchestra_benchmark_cases import BENCHMARK_ROLES
from ..orchestra_benchmark_cli import ModelRate
from .tasks import TASKS


MIN_EASY_SHARE = 14 / 15
MIN_EASY_ANSWERS = 3
MIN_REPEATS = 2
# One wrong part in the four answers of `reasoning` costs 6 points. A gap of that size says little about a model.
CLOSE = 0.07


@dataclass(frozen=True, slots=True)
class Row:
    result: CandidateResult
    share: float
    seconds: float | None
    output: float | None
    cost: float | None

    @property
    def candidate(self) -> CandidateSpec:
        return self.result.candidate


def _spec(data: Mapping) -> CandidateSpec:
    return CandidateSpec(data["provider"], data["model"], data.get("effort"))


def _mean(values: Sequence) -> float | None:
    return None if None in values else mean(values)


def _trial(record: dict, rate: ModelRate | None) -> TrialMetric:
    job, used, made = record["job"], record["input_tokens"], record["output_tokens"]
    known = bool(used) and made is not None
    return TrialMetric(
        case_id=f"{job['task']}-{job['repeat']}",
        passed=record["grade"]["passed"],
        reason=f"score {record['grade']['score']:.3f}",
        input_tokens=used,
        output_tokens=made,
        total_tokens=used + made if known else None,
        cost_usd=(used * rate.input_usd_per_1m + made * rate.output_usd_per_1m) / 1e6 if known and rate else None,
        latency_ms=record["latency_ms"],
        tokens_verified=known,
        error="provider_error" if record["error"] else None,
    )


def rows_by_role(records: Sequence[dict], easy: Sequence[dict], rates: Mapping[str, ModelRate]) -> dict[str, list[Row]]:
    """The models that did every hard task of a role equally often and know its easy questions."""
    passed, answers = defaultdict(dict), defaultdict(list)
    for record in easy:
        job = record["job"]
        passed[job["role"], _spec(job["candidate"])][job["round"], job["case"]] = record["trial"]["passed"]
    for record in records:
        answers[record["job"]["role"], _spec(record["job"])].append(record)
    rows = defaultdict(list)
    for (role, candidate), group in answers.items():
        tasks = {task.task_id for task in TASKS.values() if task.role == role}
        repeats = Counter(record["job"]["task"] for record in group)
        if set(repeats) != tasks or len(set(repeats.values())) > 1 or min(repeats.values()) < MIN_REPEATS:
            continue
        known = passed[role, candidate].values()
        if len(known) < MIN_EASY_ANSWERS or mean(known) < MIN_EASY_SHARE:
            continue
        rate = rates.get(f"{candidate.provider}:{candidate.model}")
        result = build_candidate_result(role, candidate, [_trial(record, rate) for record in group])
        times = _mean([trial.latency_ms for trial in result.trials])
        rows[role].append(Row(
            result,
            share=round(mean(record["grade"]["score"] for record in group), 4),
            seconds=times and times / 1000,
            output=_mean([trial.output_tokens for trial in result.trials]),
            cost=_mean([trial.cost_usd for trial in result.trials]),
        ))
    return rows


def _balanced(rows: Sequence[Row]) -> Row:
    """Within a provider the weights of the README's score decide, between providers only time is comparable."""
    finalists = []
    for provider in sorted({row.candidate.provider for row in rows}):
        group = [row for row in rows if row.candidate.provider == provider]
        seconds, output = min(row.seconds for row in group), min(row.output for row in group)
        finalists.append(max(
            group, key=lambda row: 0.6 * row.share + 0.2 * seconds / row.seconds + 0.2 * output / row.output
        ))
    return min(finalists, key=lambda row: (row.seconds, -row.share))


def choose(profile: str, rows: Sequence[Row]) -> Row | None:
    """The model of one role in one set, or None when nothing was measured for it."""
    best = max((row.share for row in rows), default=0)
    if not best:
        return None
    if profile == "quality":
        return min(rows, key=lambda row: (-row.share, row.seconds or inf))
    close = [row for row in rows if row.share >= round(best - CLOSE, 4)]
    if profile == "optimized":
        close = [row for row in close if row.seconds and row.output]
        return _balanced(close) if close else None
    used = {"token_savings": lambda row: row.output, "economic": lambda row: row.cost}[profile]
    close = [row for row in close if used(row) is not None]
    return min(close, key=lambda row: (used(row), -row.share), default=None)


def create_hard_run(
    rows: Mapping[str, Sequence[Row]], catalog: Mapping[str, list[dict]], tool_roles: Mapping[str, dict]
) -> tuple[BenchmarkRun, dict[str, dict[str, Row]]]:
    """The record for the panel and the chosen rows. `tool_roles` go into Optimize, no task here measures them."""
    chosen = {
        profile: {role: row for role in BENCHMARK_ROLES if (row := choose(profile, rows.get(role, ())))}
        for profile in PROFILE_NAMES
    }
    if not chosen["quality"]:
        raise BenchmarkValidationError("No model passed the easy questions and did every hard task of its role twice.")
    profiles = {
        profile: {role: row.candidate.to_assignment() for role, row in picks.items()} for profile, picks in chosen.items()
    }
    profiles["optimized"].update(tool_roles)
    results = [row.result for role in BENCHMARK_ROLES for row in rows.get(role, ())]
    used = {result.candidate.provider for result in results}
    run = create_benchmark_run(
        results,
        compute_catalog_fingerprint({provider: models for provider, models in catalog.items() if provider in used}),
        suite_version=HARD_SUITE_VERSION,
    )
    return replace(run, profiles=profiles, omitted_roles={
        profile: tuple(
            role for role in (OPTIMIZED_ROLES if profile == "optimized" else BENCHMARK_ROLES) if role not in roles
        )
        for profile, roles in profiles.items()
    }), chosen
