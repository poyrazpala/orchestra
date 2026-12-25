"""Offline contract tests for the benchmark matrix planner and runner."""

from __future__ import annotations

import tests  # Must stay first: isolates settings, tools and the network.

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import benchmark.orchestra_benchmark as bench
import benchmark.orchestra_benchmark_cases as cases
from benchmark.orchestra_benchmark_matrix import build_plan, run_matrix
from benchmark.orchestra_benchmark_matrix_cases import get_final_cases


def asdict_layout():
    return {
        role: [asdict(case) for case in (*cases.get_cases_for_role(role), *get_final_cases(role))]
        for role in cases.BENCHMARK_ROLES
    }


def _expected_text(case: cases.BenchmarkCase) -> str:
    return json.dumps(case.expected) if isinstance(case.expected, dict) else case.expected


class _Catalog:
    def __init__(self, data: dict[str, list[dict]]) -> None:
        self.data = data
        self.calls: list[str] = []

    def __call__(self, provider: str) -> list[dict]:
        self.calls.append(provider)
        return self.data.get(provider, [])


class _Adapter:
    def __init__(self, *, interrupt_at: int | None = None) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.interrupt_at = interrupt_at
        self.interrupted = False

    def run_case(self, role, spec, case, *, timeout_seconds=None):
        self.calls.append((role, spec.candidate_id, case.case_id))
        if self.interrupt_at == len(self.calls) and not self.interrupted:
            self.interrupted = True
            raise KeyboardInterrupt
        # Zero telemetry without verification means unknown, not measured zero.
        return bench.RawTrialResponse(
            text=_expected_text(case), total_tokens=0, cost_usd=0.0,
            tokens_verified=False, cost_verified=False,
        )


class _MeasuredAdapter(_Adapter):
    def run_case(self, role, spec, case, *, timeout_seconds=None):
        self.calls.append((role, spec.candidate_id, case.case_id))
        # Provider/model telemetry is verified so the planner can rank it.
        return bench.RawTrialResponse(
            text=_expected_text(case), input_tokens=10, output_tokens=5,
            total_tokens=15, cost_usd=0.001, latency_ms=100,
            tokens_verified=True, cost_verified=True,
        )


def _catalog(*, two_codex: bool = False, claude: bool = False) -> _Catalog:
    codex = [{"model": "gpt-alpha", "efforts": ["low", "medium", "persistent", "low"]}]
    if two_codex:
        codex.append({"model": "gpt-beta", "efforts": ["high"]})
    return _Catalog({
        "codex": codex,
        "antigravity": [{"model": "gemini-alpha", "efforts": ["low", "low"]}],
        "claude": [{"model": "sonnet", "efforts": ["low"]}] if claude else [],
        # Other providers and models outside the requested families are excluded.
        "opencode": [{"model": "claude-alpha", "efforts": ["high"]}],
    })


class BenchmarkMatrixTests(unittest.TestCase):
    def test_plan_filters_families_deduplicates_and_counts_calls(self):
        catalog = _catalog(two_codex=True, claude=True)
        plan = build_plan(catalog_loader=catalog)

        self.assertEqual(sorted(catalog.calls), ["antigravity", "claude", "codex"])
        candidates = plan.candidates
        self.assertTrue(all(isinstance(candidate, bench.CandidateSpec) for candidate in candidates))
        ids = [candidate.candidate_id for candidate in candidates]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(item.provider == "codex" and item.model.startswith("gpt-") or
                            item.provider == "antigravity" and item.model.startswith("gemini-") or
                            item.provider == "claude" and item.model == "sonnet"
                            for item in candidates))
        self.assertTrue(any(item.effort == "persistent" for item in candidates))
        self.assertIn(bench.CandidateSpec("claude", "sonnet", "low"), candidates)
        self.assertEqual(plan.screen_calls, len(candidates) * len(cases.BENCHMARK_ROLES) * 3)
        self.assertEqual(plan.max_calls, plan.screen_calls + len(cases.BENCHMARK_ROLES) * 3 * 4 * 3)

    def test_only_limits_the_plan_to_providers_and_models(self):
        catalog = _catalog(two_codex=True, claude=True)
        plan = build_plan(catalog, only=("claude", "codex:gpt-beta"))
        self.assertEqual(plan.candidates, (
            bench.CandidateSpec("codex", "gpt-beta", "high"), bench.CandidateSpec("claude", "sonnet", "low"),
        ))
        # The other providers are not even asked, and their catalog does not count.
        self.assertEqual(sorted(catalog.calls), ["claude", "codex"])
        self.assertEqual(set(plan.catalog), {"claude", "codex"})
        self.assertEqual(len(build_plan(catalog, only=("codex", "codex:gpt-beta")).candidates), 4)
        for name, message in (("opencode", "no provider 'opencode'"), ("claude:opus", "no matrix model 'opus'")):
            with self.subTest(name=name), self.assertRaisesRegex(bench.BenchmarkValidationError, message):
                build_plan(catalog, only=(name,))

    def test_exact_call_budgets_for_four_and_five_flat_candidates(self):
        for count, screen, maximum in ((4, 60, 240), (5, 75, 255)):
            with self.subTest(candidates=count):
                catalog = _Catalog({
                    "codex": [{"model": f"gpt-{i}", "efforts": []} for i in range(count)],
                    "antigravity": [],
                })
                plan = build_plan(catalog_loader=catalog)
                self.assertEqual(len(plan.candidates), count)
                self.assertEqual(plan.screen_calls, screen)
                self.assertEqual(plan.max_calls, maximum)

    def test_empty_efforts_produce_one_pinned_candidate(self):
        plan = build_plan(catalog_loader=_Catalog({
            "codex": [{"model": "gpt-pinned", "efforts": []}],
            "antigravity": [],
        }))
        matches = [item for item in plan.candidates if item.model == "gpt-pinned"]
        self.assertEqual(len(matches), 1)
        self.assertIsNone(matches[0].effort)

    def test_budget_below_plan_fails_before_adapter_or_checkpoint_write(self):
        plan = build_plan(catalog_loader=_catalog())
        adapter = _Adapter()
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "matrix.json"
            with self.assertRaises((ValueError, RuntimeError)):
                run_matrix(plan, checkpoint, max_calls=plan.max_calls - 1, adapter=adapter)
            self.assertEqual(adapter.calls, [])
            self.assertFalse(checkpoint.exists())

    def test_matrix_records_screen_and_four_final_rounds(self):
        plan = build_plan(catalog_loader=_catalog())
        adapter = _Adapter()
        with tempfile.TemporaryDirectory() as tmp:
            measurements = run_matrix(plan, Path(tmp) / "matrix.json", max_calls=plan.max_calls, adapter=adapter)

        self.assertTrue(measurements)
        self.assertEqual(len(measurements), len(adapter.calls))
        self.assertTrue(all(item.round_index in (0, 1, 2, 3, 4) for item in measurements))
        for item in measurements:
            self.assertIn(item.role, cases.BENCHMARK_ROLES)
            self.assertIsInstance(item.trial, bench.TrialMetric)
        for role in cases.BENCHMARK_ROLES:
            final = [item for item in measurements if item.role == role and item.round_index > 0]
            self.assertEqual({item.round_index for item in final}, {1, 2, 3, 4})
            finalists = {item.candidate for item in final}
            self.assertEqual(len(finalists), 3)
            self.assertEqual({item.provider for item in finalists}, {"codex", "antigravity"})
            for candidate in finalists:
                for round_index in range(1, 5):
                    self.assertEqual(sum(
                        item.round_index == round_index and item.candidate == candidate
                        for item in final
                    ), 3)

    def test_resume_does_not_repeat_completed_calls_and_terminally_accounts_inflight(self):
        plan = build_plan(catalog_loader=_catalog())
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "matrix.json"
            interrupted = _Adapter(interrupt_at=5)
            with self.assertRaises(KeyboardInterrupt):
                run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=interrupted)
            first_calls = list(interrupted.calls)
            resumed = _Adapter()
            result = run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=resumed)

        # The interrupted screen call is reserved durably and must never be replayed.
        screen_resumed = resumed.calls[:plan.screen_calls - len(first_calls)]
        self.assertFalse(set(first_calls) & set(screen_resumed))
        self.assertEqual(sum(item.trial.error == "interrupted" for item in result), 1)
        self.assertEqual(len(result), len(first_calls) + len(resumed.calls))

    def test_usage_limit_stops_the_run_without_blaming_the_model(self):
        plan = build_plan(catalog_loader=_catalog())

        class Limited(_Adapter):
            def run_case(self, role, spec, case, *, timeout_seconds=None):
                if len(self.calls) == 5:
                    raise bench.ProviderLimitError("codex reached its usage limit.")
                return super().run_case(role, spec, case, timeout_seconds=timeout_seconds)

        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "matrix.json"
            limited = Limited()
            with self.assertRaises(bench.ProviderLimitError):
                run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=limited)
            state = json.loads(checkpoint.read_text())
            self.assertEqual((len(state["records"]), state["reserved"]), (5, None))
            resumed = _Adapter()
            result = run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=resumed)
        self.assertEqual(len(result), 5 + len(resumed.calls))
        self.assertFalse(set(limited.calls) & set(resumed.calls[:plan.screen_calls - 5]))
        self.assertTrue(all(item.trial.error is None for item in result))

    def test_checkpoint_saved_with_the_old_chef_name_resumes_without_repeating_calls(self):
        plan = build_plan(catalog_loader=_catalog())
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "matrix.json"
            interrupted = _Adapter(interrupt_at=5)
            with self.assertRaises(KeyboardInterrupt):
                run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=interrupted)
            current = json.loads(checkpoint.read_text())
            old = json.loads(json.dumps(current).replace('"chief', '"chef'))
            layout = json.dumps(asdict_layout(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            old["header"]["fixtures"] = hashlib.sha256(layout.replace('"chief', '"chef').encode()).hexdigest()
            self.assertNotEqual(old["header"], current["header"])
            checkpoint.write_text(json.dumps(old))

            resumed = _Adapter()
            result = run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=resumed)
            saved = checkpoint.read_text()
        self.assertFalse(set(interrupted.calls) & set(resumed.calls[:plan.screen_calls - 5]))
        self.assertEqual(len(result), 5 + len(resumed.calls))
        self.assertNotIn("chef", saved)
        self.assertEqual(json.loads(saved)["header"], current["header"])

    def test_completed_checkpoint_returns_without_provider_invocations(self):
        plan = build_plan(catalog_loader=_catalog())
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "matrix.json"
            run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=_Adapter())
            second = _Adapter()
            result = run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=second)
        self.assertTrue(result)
        self.assertEqual(second.calls, [])

    def test_checkpoint_fingerprint_drift_is_rejected_before_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "matrix.json"
            original = build_plan(catalog_loader=_catalog())
            run_matrix(original, checkpoint, max_calls=original.max_calls, adapter=_Adapter())
            changed = build_plan(catalog_loader=_Catalog({
                "codex": [{"model": "gpt-different", "efforts": ["low"]}],
                "antigravity": [{"model": "gemini-alpha", "efforts": ["low"]}],
            }))
            adapter = _Adapter()
            with self.assertRaises((ValueError, RuntimeError)):
                run_matrix(changed, checkpoint, max_calls=changed.max_calls, adapter=adapter)
            self.assertEqual(adapter.calls, [])

    def test_checkpoint_rate_drift_is_rejected_before_adapter(self):
        plan = build_plan(catalog_loader=_catalog())
        from benchmark.orchestra_benchmark_cli import ModelRate
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "matrix.json"
            run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=_Adapter(), rates={
                "codex:gpt-alpha": ModelRate(1.0, 2.0),
            })
            adapter = _Adapter()
            with self.assertRaises((ValueError, RuntimeError)):
                run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=adapter, rates={
                    "codex:gpt-alpha": ModelRate(1.1, 2.0),
                })
            self.assertEqual(adapter.calls, [])

    def test_corrupt_and_duplicate_checkpoint_records_are_rejected(self):
        plan = build_plan(catalog_loader=_catalog())
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "matrix.json"
            adapter = _Adapter()
            run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=adapter)
            state = json.loads(checkpoint.read_text())
            checkpoint.write_text("{broken", encoding="utf-8")
            with self.assertRaises((ValueError, RuntimeError)):
                run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=_Adapter())
            state["records"].append(state["records"][0])
            checkpoint.write_text(json.dumps(state), encoding="utf-8")
            duplicate = _Adapter()
            with self.assertRaises((ValueError, RuntimeError)):
                run_matrix(plan, checkpoint, max_calls=plan.max_calls, adapter=duplicate)
            self.assertEqual(duplicate.calls, [])

    def test_unverified_zero_telemetry_remains_unknown(self):
        plan = build_plan(catalog_loader=_catalog())
        with tempfile.TemporaryDirectory() as tmp:
            measurements = run_matrix(plan, Path(tmp) / "matrix.json", max_calls=plan.max_calls, adapter=_Adapter())
        self.assertTrue(measurements)
        for measurement in measurements:
            self.assertIsNone(measurement.trial.effective_total_tokens)
            self.assertIsNone(measurement.trial.effective_cost_usd)

    def test_verified_tokens_and_duration_participate_in_ordering(self):
        metrics = {
            "gpt-a": (100, 100), "gpt-b": (90, 90), "gpt-fast": (5, 500),
            "gpt-small": (500, 5), "gemini-variant-high": (150, 150),
        }
        plan = build_plan(_Catalog({
            "codex": [{"model": key, "efforts": ["high"]} for key in metrics if key.startswith("gpt-")],
            "antigravity": [{"model": "gemini-variant-high", "efforts": []}],
        }))

        class MeasuredAdapter:
            def run_case(self, role, candidate, case, *, timeout_seconds=None):
                latency, tokens = metrics[candidate.model]
                return bench.RawTrialResponse(
                    text=_expected_text(case), total_tokens=tokens, latency_ms=latency,
                    tokens_verified=True,
                )

        with tempfile.TemporaryDirectory() as tmp:
            result = run_matrix(
                plan, Path(tmp) / "matrix.json", max_calls=plan.max_calls, adapter=MeasuredAdapter()
            )
        self.assertEqual(
            {item.candidate.model for item in result if item.round_index > 0},
            {"gpt-fast", "gpt-small", "gemini-variant-high"},
        )


if __name__ == "__main__":
    unittest.main()
