"""Command line interface of Orchestra Benchmark V3."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

from ..hard.cli import DEFAULT_TIMEOUT, parse_candidate
from ..orchestra_benchmark import (
    BenchmarkStoreError,
    BenchmarkValidationError,
    CandidateSpec,
    ProviderLimitError,
    default_benchmark_store_path,
    validate_candidate,
)
from ..orchestra_benchmark_cases import BenchmarkCase
from ..orchestra_benchmark_matrix_checkpoint import lock_checkpoint, save_checkpoint
from ..orchestra_benchmark_providers import ProviderBenchmarkAdapter
from . import grading
from .cases import CASES
from .report import MIN_REPEATS, WEIGHTS, model_name, summarize, table


# Raise it when the way of asking or saving changes. Changed cases or grading are found without it.
PROTOCOL = 1
ROLE = "chief"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Orchestra Benchmark V3: two turn tasks for the Chief.")
    parser.add_argument("--store", type=Path, help="Results file (default: benchmark-v3.json in ~/.orchestra).")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="Show the tasks.")
    show = commands.add_parser("show", help="Show the saved results.")
    show.add_argument("--json", action="store_true")
    commands.add_parser("report", help="Print the saved results as a Markdown table.")
    run = commands.add_parser("run", help="Ask the models. Answers that are saved already are not asked again.")
    run.add_argument(
        "--candidate", action="append", required=True, metavar="chief=PROVIDER:MODEL[:EFFORT]", help="Can be repeated."
    )
    run.add_argument("--max-calls", type=int, required=True, help="Stop before the first call if more are needed.")
    run.add_argument("--task", action="append", choices=list(CASES), help="Only this task. Can be repeated.")
    run.add_argument("--repeats", type=int, default=MIN_REPEATS)
    run.add_argument("--timeout-seconds", type=int, default=DEFAULT_TIMEOUT)
    run.add_argument("--dry-run", action="store_true", help="Only count the calls.")
    return parser


def header(timeout: int) -> dict:
    fixtures = hashlib.sha256(json.dumps(CASES, sort_keys=True).encode())
    fixtures.update(Path(grading.__file__).read_bytes())  # The prompts and the scoring.
    return {"benchmark": "v3", "protocol": PROTOCOL, "fixtures": fixtures.hexdigest(), "timeout": timeout}


def _key(job: dict) -> str:
    return json.dumps(job, sort_keys=True)


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("invalid V3 data")


def _check_job(job: dict) -> None:
    _require({"task", "provider", "model", "repeat"} <= set(job) <= {"task", "provider", "model", "repeat", "effort"})
    _require(job["task"] in CASES and type(job["repeat"]) is int and job["repeat"] >= 1)
    _require("effort" not in job or isinstance(job["effort"], str))
    validate_candidate(ROLE, {name: job[name] for name in ("provider", "model", "effort") if name in job})


def _check_usage(data: dict) -> None:
    for name in ("latency_ms", "input_tokens", "output_tokens"):
        _require(data[name] is None or (type(data[name]) is int and data[name] >= 0))


def _check_record(record: dict) -> None:
    _require(set(record) == {"job", "scores", "error", "latency_ms", "input_tokens", "output_tokens", "answers"})
    job, answers, error, scores = record["job"], record["answers"], record["error"], record["scores"]
    _check_job(job)
    _check_usage(record)
    _require(error is None or (isinstance(error, str) and bool(error)))
    _require(isinstance(answers, list) and len(answers) in ((1, 2) if error else (2,)))
    _require(all(isinstance(answer, str) for answer in answers))
    _require(set(scores) == set(WEIGHTS) and all(type(score) in (int, float) for score in scores.values()))
    # The scores must be the ones that the saved answers earn.
    expected = dict.fromkeys(WEIGHTS, 0.0) if error else grading.grade(CASES[job["task"]], *answers)
    _require(scores == expected)


def _check_state(state: dict, timeout: int) -> None:
    _require(set(state) == {"header", "records", "reserved"} and state["header"] == header(timeout))
    _require(isinstance(state["records"], list))
    known = set()
    for record in state["records"]:
        _check_record(record)
        key = _key(record["job"])
        _require(key not in known)
        known.add(key)
    reserved = state["reserved"]
    _require(reserved is None or isinstance(reserved, dict))
    for key, turn in (reserved or {}).items():
        job = json.loads(key)
        _check_job(job)
        _require(key == _key(job) and key not in known)
        _require(set(turn) == {"text", "error", "latency_ms", "input_tokens", "output_tokens"})
        _require(isinstance(turn["text"], str) and turn["error"] is None)
        _check_usage(turn)


def load(path: Path, timeout: int | None = None) -> dict:
    """The checked state of the file. Without a timeout, the one that it was saved with counts."""
    state = {"header": header(timeout), "records": [], "reserved": None}
    if path.exists():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            saved = state["header"]["timeout"]
            _require(type(saved) is int and saved > 0)
            _check_state(state, saved if timeout is None else timeout)
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError, BenchmarkValidationError) as error:
            raise BenchmarkValidationError(
                f"{path} is damaged, or its cases, grading or timeout differ from this run. It was not changed."
            ) from error
    state["reserved"] = state["reserved"] or {}  # First turns that still wait for their second one.
    return state


def _turn(adapter, candidate: CandidateSpec, task: str, prompt: str) -> dict:
    raw = adapter.run_case(ROLE, candidate, BenchmarkCase(task, ROLE, prompt, ""))
    return {
        "text": raw.text,
        "error": raw.error,
        "latency_ms": raw.latency_ms,
        "input_tokens": raw.input_tokens,
        "output_tokens": raw.output_tokens,
    }


def _record(job: dict, turns: list[dict]) -> dict:
    case, error = CASES[job["task"]], turns[-1]["error"]
    scores = dict.fromkeys(WEIGHTS, 0.0) if error else grading.grade(case, turns[0]["text"], turns[1]["text"])

    def total(name: str) -> int | None:
        values = [turn[name] for turn in turns]
        return None if None in values else sum(values)

    return {
        "job": job,
        "scores": scores,
        "error": error,
        "latency_ms": total("latency_ms"),
        "input_tokens": total("input_tokens"),
        "output_tokens": total("output_tokens"),
        "answers": [turn["text"] for turn in turns],
    }


def run(args, path: Path, adapter=None) -> None:
    if args.repeats < 1 or args.timeout_seconds < 1 or args.max_calls < 0:
        raise BenchmarkValidationError("--repeats, --timeout-seconds or --max-calls is out of range.")
    pairs = [parse_candidate(text) for text in args.candidate]
    if any(role != ROLE for role, _ in pairs):
        raise BenchmarkValidationError("V3 only tests the Chief: write chief=PROVIDER:MODEL[:EFFORT].")
    jobs = [
        ({"task": task, **candidate.to_assignment(), "repeat": repeat}, candidate)
        for repeat in range(1, args.repeats + 1)
        for task in CASES
        if not args.task or task in args.task
        for candidate in dict.fromkeys(candidate for _, candidate in pairs)
    ]

    def plan(state: dict) -> list:
        known = {_key(record["job"]) for record in state["records"]}
        missing = [(job, candidate) for job, candidate in jobs if _key(job) not in known]
        calls = sum(1 if _key(job) in state["reserved"] else 2 for job, _ in missing)
        print(f"{len(jobs)} answers, {len(missing)} to ask, {calls} calls. Results: {path}", file=sys.stderr)
        if calls > args.max_calls:
            raise BenchmarkValidationError(f"{calls} calls are needed, --max-calls allows {args.max_calls}.")
        return missing

    if args.dry_run:
        plan(load(path, args.timeout_seconds))
        return
    adapter = adapter or ProviderBenchmarkAdapter(timeout_seconds=args.timeout_seconds)
    with lock_checkpoint(path):
        state = load(path, args.timeout_seconds)
        for job, candidate in plan(state):
            key, task, case = _key(job), job["task"], CASES[job["task"]]
            first = state["reserved"].get(key)
            if first is None:
                first = _turn(adapter, candidate, task, grading.first_prompt(case))
            turns = [first]
            if not first["error"]:
                # Saved before the second call, so a limit or an interrupt does not cost this turn again.
                state["reserved"][key] = first
                save_checkpoint(path, state)
                turns.append(_turn(adapter, candidate, task, grading.second_prompt(case, first["text"])))
            record = _record(job, turns)
            state["reserved"].pop(key, None)
            state["records"].append(record)
            save_checkpoint(path, state)
            scores = " ".join(f"{name} {record['scores'][name]:.0%}" for name in WEIGHTS)
            failed = f" error: {record['error']}" if record["error"] else ""
            print(f"{task} {model_name(job)} #{job['repeat']}: {scores}{failed}", file=sys.stderr, flush=True)


def main(argv=None, adapter=None) -> int:
    args = _parser().parse_args(argv)
    try:
        path = args.store.expanduser() if args.store else default_benchmark_store_path().with_name("benchmark-v3.json")
        if args.command == "list":
            for task, case in CASES.items():
                print(f"{task}: level {case['level']}")
        elif args.command == "run":
            run(args, path, adapter)
        elif args.command == "report":
            print(table(summarize(load(path)["records"])))
        else:
            rows = summarize(load(path)["records"])
            if args.json:
                print(json.dumps(rows))
            else:
                for row in rows:
                    state = "leader" if row["leader"] else "eligible" if row["eligible"] else "not eligible"
                    print(
                        f"{row['model']}: score {row['score']:.1%}, worst {row['worst']:.0%}, "
                        f"{row['answers']} answers, {row['errors']} errors, {state}"
                    )
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Finished turns are saved. Run the same command to go on.", file=sys.stderr)
        return 130
    except ProviderLimitError as error:
        print(f"{error} Finished turns are saved. Run the same command after the limit resets.", file=sys.stderr)
        return 1
    except (BenchmarkStoreError, BenchmarkValidationError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
