"""Command line interface for the hard Orchestra tasks."""

import argparse
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import json
from pathlib import Path
from statistics import mean, median
import sys

from ..orchestra_benchmark import (
    TOOL_ROLES,
    BenchmarkStoreError,
    BenchmarkValidationError,
    CandidateSpec,
    ProviderLimitError,
    default_benchmark_store_path,
    load_benchmark_run,
    save_benchmark_run,
    validate_candidate,
)
from ..orchestra_benchmark_cases import BENCHMARK_ROLES, BenchmarkCase
from ..orchestra_benchmark_cli import BenchmarkCLIError, load_rates_file, snapshot_catalogs
from ..orchestra_benchmark_matrix_checkpoint import lock_checkpoint, save_checkpoint
from ..orchestra_benchmark_providers import ProviderBenchmarkAdapter, validate_candidate_in_catalog
from . import sandbox
from .report import tables
from .sets import create_hard_run, rows_by_role
from .tasks import TASKS, HardTask, no_answer


DEFAULT_TIMEOUT = 900
MAX_PARALLEL = 4


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Give models hard tasks of their role and score the answers.")
    parser.add_argument("--store", type=Path, help="Results file (default: benchmark-hard.json in ~/.orchestra).")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="Show the tasks.")
    show = commands.add_parser("show", help="Show the saved results.")
    show.add_argument("--json", action="store_true")
    commands.add_parser("regrade", help="Score the saved answers again without calling a model.")
    run = commands.add_parser("run", help="Ask the models. Answers that are saved already are not asked again.")
    run.add_argument("--max-calls", type=int, required=True, help="Stop before the first call if more are needed.")
    run.add_argument(
        "--candidate", action="append", default=[], metavar="ROLE=PROVIDER:MODEL[:EFFORT]", help="Can be repeated."
    )
    run.add_argument(
        "--finalists", action="append", default=[], type=Path, metavar="CHECKPOINT",
        help="Take the finalists of every role from this checkpoint of orchestra-matrix. Can be repeated.",
    )
    run.add_argument("--task", action="append", default=[], choices=sorted(TASKS), help="Only this task. Can be repeated.")
    run.add_argument("--repeats", type=int, default=1)
    run.add_argument("--parallel", type=int, default=1, help=f"Calls at the same time, up to {MAX_PARALLEL}.")
    run.add_argument("--timeout-seconds", type=int, default=DEFAULT_TIMEOUT)
    publish = commands.add_parser("publish", help="Build the model sets of /orchestra from the saved results.")
    publish.add_argument(
        "--matrix", action="append", required=True, type=Path, metavar="CHECKPOINT",
        help="Checkpoint of orchestra-matrix with the easy questions of these models. Can be repeated.",
    )
    report = commands.add_parser("report", help="Print the saved results as Markdown tables for benchmark/results.")
    for command in (publish, report):
        command.add_argument(
            "--results", action="append", default=[], type=Path, metavar="FILE",
            help="Results file of the hard tasks (default: the one of --store). Can be repeated.",
        )
    publish.add_argument("--rates", type=Path, help="Prices in USD. The Ekonomik set needs them.")
    return parser


def parse_candidate(text: str) -> tuple[str, CandidateSpec]:
    role, _, rest = text.partition("=")
    parts = rest.split(":")
    if role not in BENCHMARK_ROLES or len(parts) not in (2, 3) or not all(parts):
        raise BenchmarkValidationError(f"Write a candidate as ROLE=PROVIDER:MODEL[:EFFORT], not {text!r}.")
    return role, validate_candidate(role, CandidateSpec(*parts))


def read_finalists(path: Path) -> list[tuple[str, CandidateSpec]]:
    """The candidates that reached the final rounds of the matrix, each with its role."""
    try:
        jobs = [record["job"] for record in json.loads(path.read_text(encoding="utf-8"))["records"]]
        found = [
            (job["role"], CandidateSpec(**{key: job["candidate"].get(key) for key in ("provider", "model", "effort")}))
            for job in jobs
            if job["round"] > 0
        ]
    except (KeyError, TypeError, ValueError) as error:
        raise BenchmarkValidationError(f"{path} is not a matrix checkpoint.") from error
    if not found:
        raise BenchmarkValidationError(f"{path} has no finalists yet.")
    return [(role, validate_candidate(role, candidate)) for role, candidate in dict.fromkeys(found)]


def job_key(task: HardTask, candidate: CandidateSpec, repeat: int) -> dict:
    # A changed task is a new task. Answers to its old text do not count for it.
    text = hashlib.sha256(task.prompt.encode()).hexdigest()[:16]
    return {"task": task.task_id, "text": text, "role": task.role, **candidate.to_assignment(), "repeat": repeat}


def load(path: Path) -> dict:
    if not path.exists():
        return {"records": []}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(state["records"], list):
            return state
    except (KeyError, TypeError, ValueError):
        pass
    raise BenchmarkValidationError(f"{path} is not a results file of the hard tasks.")


def ask(adapter, task: HardTask, candidate: CandidateSpec, repeat: int) -> dict:
    raw = adapter.run_case(task.role, candidate, BenchmarkCase(task.task_id, task.role, task.prompt, ""))
    grade = no_answer(raw.error) if raw.error else task.grade(raw.text)
    return {
        "job": job_key(task, candidate, repeat),
        "grade": grade,
        "error": raw.error,
        "latency_ms": raw.latency_ms,
        "input_tokens": raw.input_tokens,
        "output_tokens": raw.output_tokens,
        "answer": raw.text,
    }


def run(args, path: Path, adapter=None) -> dict:
    if args.repeats < 1 or not 1 <= args.parallel <= MAX_PARALLEL or args.timeout_seconds < 1:
        raise BenchmarkValidationError("--repeats, --parallel or --timeout-seconds is out of range.")
    pairs = [parse_candidate(text) for text in args.candidate]
    for checkpoint in args.finalists:
        pairs += read_finalists(checkpoint.expanduser())
    if not pairs:
        raise BenchmarkValidationError("Name the models with --candidate or --finalists.")
    adapter = adapter or ProviderBenchmarkAdapter(timeout_seconds=args.timeout_seconds)
    with lock_checkpoint(path):
        state = load(path)
        known = {json.dumps(record["job"], sort_keys=True) for record in state["records"]}
        jobs = [
            (task, candidate, repeat)
            for repeat in range(1, args.repeats + 1)
            for task in TASKS.values()
            if not args.task or task.task_id in args.task
            for role, candidate in dict.fromkeys(pairs)
            if role == task.role
        ]
        missing = [job for job in jobs if json.dumps(job_key(*job), sort_keys=True) not in known]
        print(f"{len(jobs)} answers, {len(missing)} to ask. Results: {path}", file=sys.stderr, flush=True)
        if len(missing) > args.max_calls:
            raise BenchmarkValidationError(f"{len(missing)} calls are needed, --max-calls allows {args.max_calls}.")
        limit, running = None, set()
        with ThreadPoolExecutor(args.parallel) as pool:
            while running or (missing and limit is None):
                while missing and limit is None and len(running) < args.parallel:
                    running.add(pool.submit(ask, adapter, *missing.pop(0)))
                finished, running = wait(running, return_when=FIRST_COMPLETED)
                for future in finished:
                    try:
                        record = future.result()
                    except ProviderLimitError as error:
                        limit = error
                        continue
                    state["records"].append(record)
                    save_checkpoint(path, state)
                    print(_line(record), file=sys.stderr, flush=True)
        if limit is not None:
            raise limit
    return state


def _name(job: dict) -> str:
    return " ".join(part for part in (job["model"], job.get("effort")) if part)


def _line(record: dict) -> str:
    job, grade = record["job"], record["grade"]
    failed = f" failed: {', '.join(grade['failed'])}" if grade["failed"] else ""
    return (
        f"{job['role']} {job['task']} {_name(job)}: {grade['score']:.0%}, {(record['latency_ms'] or 0) / 1000:.0f} s, "
        f"{record['output_tokens']} output tokens{failed}"
    )


def current(records: list[dict]) -> list[dict]:
    """Without the answers to an older text of a task."""
    texts = {task.task_id: job_key(task, CandidateSpec("claude", "-"), 1)["text"] for task in TASKS.values()}
    return [record for record in records if texts.get(record["job"]["task"]) == record["job"]["text"]]


def read_all(files: list[Path]) -> list[dict]:
    files = [file.expanduser() for file in files]
    for file in files:
        if not file.exists():
            raise BenchmarkValidationError(f"{file} does not exist.")
    return [record for file in files for record in load(file)["records"]]


def publish(args, path: Path) -> None:
    """Replace the saved sets of the panel. No model is called."""
    store = default_benchmark_store_path()
    old = load_benchmark_run(store).profiles.get("optimized", {}) if store.exists() else {}
    records, easy = read_all(args.results or [path]), read_all(args.matrix)
    rates = load_rates_file(args.rates) if args.rates else {}
    try:
        rows = rows_by_role(current(records), easy, rates)
    except (KeyError, TypeError) as error:
        raise BenchmarkValidationError("--results needs answers of the hard tasks, --matrix those of the matrix.") from error
    used = {row.candidate.provider for group in rows.values() for row in group}
    catalog = snapshot_catalogs(tuple(used))
    for group in rows.values():
        for row in group:
            validate_candidate_in_catalog(row.candidate, catalog[row.candidate.provider])
    run, chosen = create_hard_run(rows, catalog, {role: old[role] for role in TOOL_ROLES if role in old})
    save_benchmark_run(store, run)
    for profile, picks in chosen.items():
        print(f"{profile}:" if picks else f"{profile}: nothing measured")
        for role, row in picks.items():
            facts = [f"{row.share:.0%}"]
            facts += [f"{row.seconds:.0f} s"] if row.seconds else []
            facts += [f"{row.output:.0f} output tokens"] if row.output else []
            facts += [f"${row.cost:.4f}"] if row.cost is not None else []
            print(f"  {role} {row.candidate.provider} {_name(row.candidate.to_assignment())}: {', '.join(facts)}")
    print(f"Saved in {store}", file=sys.stderr)


def summary(records: list[dict]) -> list[dict]:
    """One row for each role and model, best score first."""
    groups = defaultdict(list)
    for record in current(records):
        job = record["job"]
        groups[job["role"], job["provider"], _name(job)].append(record)
    rows = []
    for (role, provider, name), group in groups.items():
        output = [record["output_tokens"] for record in group if record["output_tokens"] is not None]
        rows.append({
            "role": role,
            "provider": provider,
            "model": name,
            "answers": len(group),
            "solved": sum(record["grade"]["passed"] for record in group),
            "score": round(mean(record["grade"]["score"] for record in group), 3),
            "errors": sum(record["error"] is not None for record in group),
            "median_seconds": round(median(record["latency_ms"] or 0 for record in group) / 1000, 1),
            "mean_output_tokens": round(mean(output)) if output else None,
        })
    return sorted(rows, key=lambda row: (BENCHMARK_ROLES.index(row["role"]), -row["score"], row["median_seconds"]))


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    path = args.store.expanduser() if args.store else default_benchmark_store_path().with_name("benchmark-hard.json")
    try:
        if args.command == "list":
            for task in TASKS.values():
                print(f"{task.role} {task.task_id}: {len(task.prompt)} characters")
            return 0
        if args.command == "publish":
            publish(args, path)
            return 0
        if args.command == "report":
            print(tables(read_all(args.results or [path])))
            return 0
        if args.command in ("run", "regrade") and (reason := sandbox.problem()):
            raise BenchmarkValidationError(reason)
        if args.command == "regrade":
            with lock_checkpoint(path):
                state = load(path)
                for record in state["records"]:
                    if record["job"]["task"] in TASKS and not record["error"]:
                        record["grade"] = TASKS[record["job"]["task"]].grade(record["answer"])
                save_checkpoint(path, state)
        else:
            state = run(args, path) if args.command == "run" else load(path)
        rows = summary(state["records"])
        if args.command == "show" and args.json:
            print(json.dumps(rows))
        else:
            for row in rows:
                print(
                    f"{row['role']} {row['provider']} {row['model']}: score {row['score']:.0%}, solved "
                    f"{row['solved']}/{row['answers']}, errors {row['errors']}, median {row['median_seconds']} s, "
                    f"mean output {row['mean_output_tokens']}"
                )
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Finished answers are saved. Run the same command to go on.", file=sys.stderr)
        return 130
    except ProviderLimitError as error:
        print(f"{error} Finished answers are saved. Run the same command after the limit resets.", file=sys.stderr)
        return 1
    except (BenchmarkCLIError, BenchmarkStoreError, BenchmarkValidationError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
