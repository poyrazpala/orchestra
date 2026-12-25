"""Command line interface for the opt-in Orchestra model matrix."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

from .orchestra_benchmark import (
    BenchmarkStoreError,
    BenchmarkValidationError,
    ProviderLimitError,
    default_benchmark_store_path,
    save_benchmark_run,
)
from .orchestra_benchmark_cli import BenchmarkCLIError, load_rates_file
from .orchestra_benchmark_matrix import DEFAULT_MATRIX_TIMEOUT, build_plan, run_matrix
from .orchestra_benchmark_matrix_report import create_matrix_run, summarize_measurements


def _make_parser():
    parser = argparse.ArgumentParser(
        description="Compare catalog GPT, Gemini and Claude model/effort combinations across Orchestra roles."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="Show the call budget without running models.")
    plan.add_argument("--json", action="store_true")
    run = commands.add_parser("run", help="Run or resume the matrix with an explicit call budget.")
    run.add_argument("--max-calls", type=int, required=True)
    run.add_argument(
        "--timeout-seconds", type=int, default=DEFAULT_MATRIX_TIMEOUT,
        help=f"Per-call timeout from 1 to 900 seconds (default: {DEFAULT_MATRIX_TIMEOUT}).",
    )
    run.add_argument("--checkpoint", type=Path)
    run.add_argument("--rates", type=Path, help="Optional rates file for estimated USD costs.")
    run.add_argument("--publish", action="store_true", help="Save qualified model sets for /orchestra.")
    run.add_argument("--json", action="store_true", help="Include screening and finalist metrics.")
    for command in (plan, run):
        command.add_argument(
            "--only", action="append", default=[], metavar="PROVIDER[:MODEL]",
            help="Compare only this provider or model. Can be repeated.",
        )
    return parser


def _print_report(rows):
    finalists = [row for row in rows if row["phase"] == "final"]
    if not finalists:
        print("No candidate advanced to the finalist round.")
    for row in finalists:
        candidate = row["candidate"]
        effort = candidate.get("effort")
        identity = f"{candidate['provider']}:{candidate['model']}"
        if effort:
            identity += f" ({effort})"
        print(
            f"{row['role']} {identity} "
            f"passed={row['passes']}/{row['trials']} errors={row['provider_errors']} "
            f"median_ms={row['median_latency_ms']} p90_ms={row['p90_latency_ms']} "
            f"median_input={row['median_input_tokens']} median_output={row['median_output_tokens']} "
            f"median_total={row['median_total_tokens']}"
        )


def _checkpoint_name(only):
    """A selection has its own file, so that it does not meet the calls of another plan."""
    names = [re.sub(r"[^A-Za-z0-9.]+", "-", name) for name in sorted(set(only))]
    return "-".join(["benchmark-matrix-checkpoint", *names]) + ".json"


def main(argv=None):
    args = _make_parser().parse_args(argv)
    try:
        plan = build_plan(only=args.only)
        counts = {
            "combinations_by_provider": dict(Counter(
                candidate.provider for candidate in plan.candidates
            )),
            "screen_calls": plan.screen_calls,
            "maximum_final_calls": plan.max_calls - plan.screen_calls,
            "maximum_total_calls": plan.max_calls,
        }
        if args.command == "plan":
            if args.json:
                print(json.dumps(counts))
            else:
                for provider, count in counts["combinations_by_provider"].items():
                    print(f"{provider}: {count} model/effort combinations")
                print(
                    f"Screening: {plan.screen_calls}; finalists: up to "
                    f"{counts['maximum_final_calls']}; total: up to {plan.max_calls} model calls."
                )
            return 0

        store_path = default_benchmark_store_path()
        checkpoint = (
            args.checkpoint.expanduser()
            if args.checkpoint
            else store_path.with_name(_checkpoint_name(args.only))
        )
        if checkpoint.resolve() == store_path.resolve():
            raise BenchmarkCLIError("Choose a checkpoint path separate from benchmark-results.json.")
        rates = load_rates_file(args.rates) if args.rates else None
        print(
            f"Matrix can use up to {plan.max_calls} model calls. Checkpoint: {checkpoint}",
            file=sys.stderr,
            flush=True,
        )
        measurements = run_matrix(
            plan, checkpoint, max_calls=args.max_calls, rates=rates,
            timeout_seconds=args.timeout_seconds,
        )
        rows = summarize_measurements(measurements)
        if args.json:
            print(json.dumps({"plan": counts, "calls_recorded": len(measurements), "summary": rows}))
        else:
            print(f"Recorded {len(measurements)} model calls.")
            _print_report(rows)
        if args.publish:
            run = create_matrix_run(plan, measurements)
            print(f"Saved model sets to {save_benchmark_run(store_path, run)}", file=sys.stderr)
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Run the same command to resume from the checkpoint.", file=sys.stderr)
        return 130
    except ProviderLimitError as exc:
        print(f"{exc} Finished calls are saved. Run the same command again after the limit resets.",
              file=sys.stderr)
        return 1
    except (BenchmarkCLIError, BenchmarkValidationError, BenchmarkStoreError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
