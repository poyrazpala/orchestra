"""Turn the saved answers of V3 into one row per model."""

from collections import defaultdict
from statistics import mean, median

from .cases import CASES


MIN_REPEATS = 5
# Shares of the score. The four dimensions make up the quality of one answer.
WEIGHTS = {"outcome": 0.30, "design": 0.20, "delegation": 0.15, "verification": 0.15}
RELIABILITY_WEIGHT = 0.15
SPEED_WEIGHT = 0.05
# Both turns of an answer within this time earn the whole speed share. It is fixed, so rows do not depend on each other.
REFERENCE_SECONDS = 60
TIE_MARGIN = 0.02


def model_name(job: dict) -> str:
    return f"{job['provider']}:{job['model']}:{job.get('effort') or '-'}"


def _quality(record: dict) -> float:
    if record["error"]:
        return 0.0
    return sum(weight * record["scores"][name] for name, weight in WEIGHTS.items()) / sum(WEIGHTS.values())


def _speed(record: dict) -> float:
    if record["latency_ms"] is None:
        return 0.0
    # Scaled by quality: a fast wrong answer earns nothing.
    return _quality(record) * min(1.0, REFERENCE_SECONDS * 1000 / max(record["latency_ms"], 1))


def _known_mean(values: list) -> int | None:
    known = [value for value in values if value is not None]
    return round(mean(known)) if known else None


def _row(model: str, tasks: dict[str, list[dict]], eligible: bool) -> dict:
    used = [record for records in tasks.values() for record in records]

    def over_tasks(value, combine=mean) -> float:
        # Every task weighs the same, however often it was answered.
        return mean(combine([value(record) for record in records]) for records in tasks.values())

    dimensions = {
        name: over_tasks(lambda record: 0.0 if record["error"] else record["scores"][name]) for name in WEIGHTS
    }
    reliability, speed = over_tasks(_quality, min), over_tasks(_speed)
    steady = sum(WEIGHTS[name] * dimensions[name] for name in WEIGHTS) + RELIABILITY_WEIGHT * reliability
    latencies = [record["latency_ms"] for record in used if record["latency_ms"] is not None]
    return {
        "model": model,
        "eligible": eligible,
        "leader": False,
        "score": steady + SPEED_WEIGHT * speed,
        # The score without speed. Only this decides the leaders.
        "quality": steady / (1 - SPEED_WEIGHT),
        "mean": over_tasks(_quality),
        "worst": min(map(_quality, used)),
        "reliability": reliability,
        "consistency": 1 - over_tasks(_quality, lambda values: max(values) - min(values)),
        **dimensions,
        "speed": speed,
        "answers": len(used),
        "errors": sum(record["error"] is not None for record in used),
        "tasks": {
            task: {
                "answers": len(records),
                "mean": mean(map(_quality, records)),
                "worst": min(map(_quality, records)),
                "errors": sum(record["error"] is not None for record in records),
            }
            for task, records in tasks.items()
        },
        "median_seconds": median(latencies) / 1000 if latencies else None,
        "mean_input_tokens": _known_mean([record["input_tokens"] for record in used]),
        "mean_output_tokens": _known_mean([record["output_tokens"] for record in used]),
    }


def summarize(records: list[dict]) -> list[dict]:
    """Rows of the leaders first, then the other eligible models, each group best score first.

    A model is eligible after MIN_REPEATS answers of every task. All eligible models are then compared on the
    same number of answers per task, the first ones by repeat.
    """
    found = defaultdict(lambda: defaultdict(dict))
    for record in records:
        job = record["job"]
        if job["task"] in CASES:
            found[model_name(job)][job["task"]].setdefault(job["repeat"], record)  # A repeated attempt counts once.
    models = {
        model: {task: [repeats[number] for number in sorted(repeats)] for task, repeats in tasks.items()}
        for model, tasks in found.items()
    }
    finished = {
        model: min(len(tasks.get(task, ())) for task in CASES)
        for model, tasks in models.items()
    }
    common = min((count for count in finished.values() if count >= MIN_REPEATS), default=0)
    rows = []
    for model, tasks in models.items():
        eligible = finished[model] >= MIN_REPEATS
        if eligible:
            tasks = {task: tasks[task][:common] for task in CASES}
        rows.append(_row(model, tasks, eligible))
    rivals = [row for row in rows if row["eligible"]]
    best = max((row["quality"] for row in rivals), default=0)
    for row in rivals:
        row["leader"] = len(rivals) > 1 and best > 0 and row["quality"] >= best - TIE_MARGIN - 1e-9
    return sorted(rows, key=lambda row: (not row["eligible"], not row["leader"], -row["score"], row["model"]))


def table(rows: list[dict]) -> str:
    """The rows as Markdown: one table of the models, one of their tasks."""
    columns = (
        "model", "eligible", "leader", "score", "quality", "mean", "worst", "consistency", "reliability", *WEIGHTS,
        "speed", "answers", "errors", "median_seconds", "mean_input_tokens", "mean_output_tokens",
    )

    counts = {"answers", "errors", "median_seconds", "mean_input_tokens", "mean_output_tokens"}

    def cell(name, value) -> str:
        if value is None:
            return "-"
        if isinstance(value, bool):
            return "yes" if value else "no"
        return str(value) if name == "model" or name in counts else f"{value:.1%}"

    def line(values) -> str:
        return "| " + " | ".join(values) + " |"

    body = [line(cell(name, row[name]) for name in columns) for row in rows]
    by_task = [
        line((row["model"], task, str(row["tasks"][task]["answers"]), f"{row['tasks'][task]['mean']:.1%}",
              f"{row['tasks'][task]['worst']:.1%}", str(row["tasks"][task]["errors"])))
        for row in rows
        for task in CASES
        if task in row["tasks"]
    ]
    task_columns = ("model", "task", "answers", "mean", "worst", "errors")
    note = (
        f"Leaders are tied on quality, the score without speed: within {TIE_MARGIN * 100:.0f} points of the best. "
        "Speed does not decide the tie."
    )
    return "\n".join([
        note, "", line(columns), line("---" for _ in columns), *body,
        "", line(task_columns), line("---" for _ in task_columns), *by_task,
    ])
