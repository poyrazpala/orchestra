"""Exercise the matrix command and its published panel record offline."""

import tests  # Must stay first: isolates settings, tools and the network.

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmark.orchestra_benchmark import (
    BenchmarkValidationError,
    ProviderLimitError,
    RawTrialResponse,
    TrialMetric,
    load_benchmark_run,
    refresh_optimized_profile,
)
from benchmark.orchestra_benchmark_cases import get_cases_for_role
from benchmark.orchestra_benchmark_cli import check_catalog
from benchmark.orchestra_benchmark_matrix import Measurement, build_plan, run_matrix
from benchmark.orchestra_benchmark_matrix_cases import get_final_cases
from benchmark.orchestra_benchmark_matrix_cli import main
from benchmark.orchestra_benchmark_matrix_report import create_matrix_run


class MatrixCommandTests(unittest.TestCase):
    def test_plan_and_publish_with_fake_provider(self):
        catalog = {
            "codex": [{"model": "gpt-matrix-test", "efforts": ["high"]}],
            "antigravity": [{"model": "gemini-matrix-high", "efforts": []}],
            "claude": [],
        }
        plan = build_plan(catalog.__getitem__)

        class Adapter:
            def run_case(self, role, candidate, case, *, timeout_seconds=None):
                text = case.expected if isinstance(case.expected, str) else json.dumps(case.expected)
                return RawTrialResponse(
                    text=text, input_tokens=30, output_tokens=10, total_tokens=40,
                    tokens_verified=True, latency_ms=35,
                )

        def run_with_fake(*args, **kwargs):
            return run_matrix(*args, **kwargs, adapter=Adapter())

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"ORCHESTRA_HOME": directory}),
            patch("benchmark.orchestra_benchmark_matrix_cli.build_plan", return_value=plan),
            patch("benchmark.orchestra_benchmark_matrix_cli.run_matrix", side_effect=run_with_fake) as run,
            redirect_stderr(StringIO()),
        ):
            home = Path(directory)
            manual_file = home / "agy-orchestra.json"
            manual_file.write_text('{"manual":true}', encoding="utf-8")
            manual = manual_file.read_bytes()
            store = home / "benchmark-results.json"

            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main(["plan", "--json"]), 0)
            self.assertEqual(json.loads(output.getvalue())["maximum_total_calls"], 150)
            run.assert_not_called()
            self.assertEqual(list(home.iterdir()), [manual_file])

            args = ["run", "--max-calls", "150", "--json"]
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main(args), 0)
            self.assertFalse(store.exists())
            report = json.loads(output.getvalue())
            self.assertEqual(report["calls_recorded"], 150)
            final = next(item for item in report["summary"] if item["phase"] == "final")
            self.assertEqual(final["median_input_tokens"], 30)
            self.assertEqual(final["median_output_tokens"], 10)
            self.assertEqual(final["p90_latency_ms"], 35)
            self.assertIsNone(final["median_cost_usd"])

            with redirect_stdout(StringIO()):
                self.assertEqual(main(args + ["--publish"]), 0)
            published = load_benchmark_run(store)
            self.assertEqual(published.schema_version, "2.0")
            self.assertEqual(len(published.profiles["optimized"]), 5)
            self.assertEqual(refresh_optimized_profile(published).profiles, published.profiles)
            self.assertTrue(check_catalog(store_path=store, catalog_loader=catalog.__getitem__).matched)
            self.assertEqual(manual_file.read_bytes(), manual)

    def test_a_selection_has_its_own_plan_and_checkpoint(self):
        models = {"codex": "gpt-matrix-test", "antigravity": "gemini-matrix-high", "claude": "sonnet"}
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"ORCHESTRA_HOME": directory}),
            patch("core.providers.model_options", side_effect=lambda name: [{"model": models[name], "efforts": []}]),
            patch("benchmark.orchestra_benchmark_matrix_cli.run_matrix", return_value=()) as run,
            redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors,
        ):
            for arguments, name, providers in (
                ([], "benchmark-matrix-checkpoint.json", ["codex", "antigravity", "claude"]),
                (["--only", "claude:sonnet", "--only", "antigravity"],
                 "benchmark-matrix-checkpoint-antigravity-claude-sonnet.json", ["antigravity", "claude"]),
            ):
                with self.subTest(arguments=arguments):
                    self.assertEqual(main(["run", "--max-calls", "1", *arguments]), 0)
                    plan, checkpoint = run.call_args.args
                    self.assertEqual([item.provider for item in plan.candidates], providers)
                    self.assertEqual(checkpoint.name, name)
            self.assertEqual(main(["plan", "--only", "opencode"]), 1)
        self.assertIn("The matrix has no provider 'opencode'.", errors.getvalue())

    def test_spent_quota_explains_how_to_continue(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"ORCHESTRA_HOME": directory}),
            patch("benchmark.orchestra_benchmark_matrix_cli.build_plan"),
            patch("benchmark.orchestra_benchmark_matrix_cli.run_matrix",
                  side_effect=ProviderLimitError("codex reached its usage limit.")),
            redirect_stderr(StringIO()) as errors,
        ):
            self.assertEqual(main(["run", "--max-calls", "1"]), 1)
        self.assertIn("codex reached its usage limit. Finished calls are saved.", errors.getvalue())

    def test_publish_requires_unique_evidence_and_at_least_14_correct(self):
        plan = build_plan(lambda provider: [
            {"model": "gpt-matrix-test", "efforts": ["high"]}
        ] if provider == "codex" else [])
        candidate = plan.candidates[0]
        role = "chief"
        samples = []
        for round_index in range(5):
            cases = get_final_cases(role) if round_index else get_cases_for_role(role)
            for case in cases:
                samples.append(Measurement(
                    role, candidate, round_index, TrialMetric(case.case_id, passed=True, latency_ms=35)
                ))
        first = samples[0]
        second = samples[1]
        samples[0] = replace(first, trial=replace(first.trial, passed=False))
        self.assertEqual(create_matrix_run(plan, samples).profiles["optimized"], {
            role: candidate.to_assignment()
        })
        duplicate = samples[:-1] + [samples[-2]]
        with self.assertRaises(BenchmarkValidationError):
            create_matrix_run(plan, duplicate)
        samples[1] = replace(second, trial=replace(second.trial, passed=False))
        with self.assertRaises(BenchmarkValidationError):
            create_matrix_run(plan, samples)


if __name__ == "__main__":
    unittest.main()
