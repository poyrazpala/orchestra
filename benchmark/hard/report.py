"""Tables for a file in benchmark/results: how every model did in every hard task."""

from collections import defaultdict
from statistics import mean

from ..orchestra_benchmark_cases import BENCHMARK_ROLES


def tables(records: list[dict]) -> str:
    """One table for each role, best model first. Only the answers to the newest text of a task count."""
    newest = {record["job"]["task"]: record["job"]["text"] for record in records}
    roles = defaultdict(lambda: defaultdict(list))
    for record in records:
        job = record["job"]
        if job["text"] == newest[job["task"]]:
            name = " ".join(f"`{part}`" for part in (job["model"], job.get("effort")) if part)
            roles[job["role"]][name].append(record)
    parts = []
    for role in sorted(roles, key=BENCHMARK_ROLES.index):
        tasks = list(dict.fromkeys(record["job"]["task"] for group in roles[role].values() for record in group))
        rows = []
        for name, group in roles[role].items():
            shares = [[r["grade"]["score"] for r in group if r["job"]["task"] == task] for task in tasks]
            output = [r["output_tokens"] for r in group if r["output_tokens"] is not None]
            total, seconds = mean(r["grade"]["score"] for r in group), mean(r["latency_ms"] or 0 for r in group) / 1000
            cells = [f"{mean(share):.0%}" if share else "–" for share in (*shares, [total])]
            cells += [f"{seconds:.0f} s", f"{mean(output):.0f}" if output else "–", str(len(group))]
            rows.append((-total, seconds, f"| {name} | {' | '.join(cells)} |"))
        head = ["Model", *(f"`{task}`" for task in tasks), "Average", "Time", "Output tokens", "Answers"]
        lines = [f"| {' | '.join(head)} |", "| --- |" + " ---: |" * (len(head) - 1), *(row[-1] for row in sorted(rows))]
        parts.append(f"### `{role}`\n\n" + "\n".join(lines))
    return "\n\n".join(parts)
