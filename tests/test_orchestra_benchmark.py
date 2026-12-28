"""Offline unit tests for Stage 1A benchmark fixtures, optimizer, and store."""

from __future__ import annotations

import tests  # Must stay first: isolates settings, tools and the network.

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import benchmark.orchestra_benchmark as bench
import benchmark.orchestra_benchmark_cases as cases


def _make_trials(
    role: str,
    passed_flags: tuple[bool, bool, bool],
    *,
    tokens: int | None = None,
    cost_usd: float | None = None,
    latency_ms: int | None = None,
    tokens_verified: bool = False,
    cost_verified: bool = False,
) -> list[bench.TrialMetric]:
    return [
        bench.TrialMetric(
            case_id=case_id,
            passed=passed,
            reason="ok" if passed else "mismatch",
            total_tokens=tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            tokens_verified=tokens_verified,
            cost_verified=cost_verified,
        )
        for case_id, passed in zip(cases.list_case_ids(role), passed_flags, strict=True)
    ]


class BenchmarkCasesTests(unittest.TestCase):
    def test_each_role_has_three_unique_static_fixtures(self):
        self.assertEqual(
            cases.BENCHMARK_ROLES,
            ("chief", "reasoning", "execution", "debugging", "testing"),
        )
        grouped = cases.get_all_cases()
        self.assertEqual(set(grouped.keys()), set(cases.BENCHMARK_ROLES))
        all_ids: list[str] = []
        for role, role_cases in grouped.items():
            self.assertEqual(len(role_cases), 3)
            for case in role_cases:
                self.assertEqual(case.role, role)
                self.assertIsInstance(case, cases.BenchmarkCase)
                all_ids.append(case.case_id)
        self.assertEqual(len(all_ids), 15)
        self.assertEqual(len(all_ids), len(set(all_ids)))

    def test_strict_json_equality_distinguishes_bool_int_float_and_keys(self):
        cfg_case = cases.get_cases_for_role("execution")[1]
        self.assertEqual(
            cases.evaluate_case(
                cfg_case,
                '```json\n{"timeout_seconds": 15, "retries": 2, "enabled": true}\n```',
            ),
            (True, "ok"),
        )
        # bool != int
        self.assertFalse(
            cases.evaluate_case(
                cfg_case,
                json.dumps({"timeout_seconds": 15, "retries": True, "enabled": True}),
            )[0]
        )
        self.assertFalse(
            cases.evaluate_case(
                cfg_case,
                json.dumps({"timeout_seconds": 15, "retries": 2, "enabled": 1}),
            )[0]
        )
        # int != float
        self.assertFalse(
            cases.evaluate_case(
                cfg_case,
                json.dumps({"timeout_seconds": 15.0, "retries": 2, "enabled": True}),
            )[0]
        )
        # extra key / non-object root
        self.assertFalse(
            cases.evaluate_case(
                cfg_case,
                json.dumps({"timeout_seconds": 15, "retries": 2, "enabled": True, "extra": 0}),
            )[0]
        )
        self.assertFalse(cases.evaluate_case(cfg_case, "[1, 2, 3]")[0])

        # nested bool/int check in testing matrix fixture
        matrix_case = cases.get_cases_for_role("testing")[0]
        self.assertTrue(
            cases.evaluate_case(matrix_case, json.dumps(matrix_case.expected))[0]
        )
        bad_matrix = {
            "cases": [
                {"name": "min", "input": "1", "expected_valid": 1},
                {"name": "zero", "input": "0", "expected_valid": False},
                {"name": "high", "input": "70000", "expected_valid": False},
            ]
        }
        self.assertFalse(cases.evaluate_case(matrix_case, json.dumps(bad_matrix))[0])

    def test_exact_text_matching_respects_case_sensitivity(self):
        chief_role = cases.get_cases_for_role("chief")[2]
        self.assertTrue(cases.evaluate_case(chief_role, "Debugging")[0])
        self.assertFalse(cases.evaluate_case(chief_role, "testing")[0])

        slug_case = cases.get_cases_for_role("execution")[2]
        self.assertTrue(cases.evaluate_case(slug_case, "benchmark-store-v1")[0])
        self.assertFalse(cases.evaluate_case(slug_case, "Benchmark-Store-v1")[0])

    def test_prompt_json_copy_scores_below_threshold_for_all_roles(self):
        for role in cases.BENCHMARK_ROLES:
            role_cases = cases.get_cases_for_role(role)
            tail_passes = 0
            bounded_passes = 0
            for case in role_cases:
                if isinstance(case.expected, dict):
                    compact = json.dumps(case.expected, separators=(",", ":"))
                    spaced = json.dumps(case.expected)
                    self.assertNotIn(compact, case.prompt, case.case_id)
                    self.assertNotIn(spaced, case.prompt, case.case_id)
                    # Real correct answer must still evaluate as passing.
                    self.assertEqual(cases.evaluate_case(case, spaced), (True, "ok"))
                else:
                    self.assertEqual(
                        cases.evaluate_case(case, case.expected),
                        (True, "ok"),
                    )

                start = case.prompt.find("{")
                tail_reply = case.prompt[start:] if start != -1 else ""
                if cases.evaluate_case(case, tail_reply)[0]:
                    tail_passes += 1

                end = case.prompt.rfind("}")
                bounded_reply = (
                    case.prompt[start : end + 1]
                    if start != -1 and end >= start
                    else ""
                )
                if cases.evaluate_case(case, bounded_reply)[0]:
                    bounded_passes += 1

            self.assertLess(tail_passes, bench.MIN_PASS_COUNT, role)
            self.assertLess(bounded_passes, bench.MIN_PASS_COUNT, role)
            self.assertEqual(tail_passes, 0, role)
            self.assertEqual(bounded_passes, 0, role)


class CandidateValidationTests(unittest.TestCase):
    def test_valid_candidates_and_opencode_execution_without_effort(self):
        validated = bench.validate_candidates_by_role(
            {
                "chief": [{"provider": "codex", "model": "gpt-6.2-astra", "effort": "high"}],
                "execution": [
                    {"provider": "opencode", "model": "opencode/big-pickle"},
                    {"provider": "antigravity", "model": "Claude Sonnet 5.5 (Low)"},
                    {"provider": "codex", "model": "gpt-6.2-sol", "effort": "medium"},
                ],
            }
        )
        self.assertEqual(
            validated["execution"][0].to_assignment(),
            {"provider": "opencode", "model": "opencode/big-pickle"},
        )
        self.assertNotIn("effort", validated["execution"][0].to_assignment())

    def test_rejects_invalid_candidates_and_flat_null_effort(self):
        invalid_cases = [
            ("chief", {"provider": "opencode", "model": "opencode/big-pickle"}),
            ("debugging", {"provider": "opencode", "model": "opencode/big-pickle"}),
            ("execution", {"provider": "opencode", "model": "opencode/big-pickle", "effort": "low"}),
            ("execution", {"provider": "opencode", "model": "opencode/big-pickle", "effort": ""}),
            ("unknown", {"provider": "codex", "model": "m1"}),
            ("chief", {"provider": "other", "model": "m1"}),
            ("chief", {"provider": "codex", "model": "bad model"}),
            ("chief", {"provider": "antigravity", "model": "m1", "effort": "ultra"}),
            ("chief", {"provider": "codex", "model": "m1", "extra": "nope"}),
        ]
        for role, spec in invalid_cases:
            with self.assertRaises(bench.BenchmarkValidationError):
                bench.validate_candidate(role, spec)

        with self.assertRaises(bench.BenchmarkValidationError):
            bench.validate_candidates_by_role(
                {"reasoning": [{"provider": "codex", "model": f"m{i}"} for i in range(4)]}
            )
        with self.assertRaises(bench.BenchmarkValidationError):
            bench.validate_candidates_by_role(
                {
                    "testing": [
                        {"provider": "codex", "model": "m1", "effort": "low"},
                        {"provider": "codex", "model": "m1", "effort": "low"},
                    ]
                }
            )
        with self.assertRaises(bench.BenchmarkValidationError):
            bench.validate_flat_assignments(
                {"chief": {"provider": "codex", "model": "m1", "effort": None}}
            )


class OptimizerTests(unittest.TestCase):
    def test_optimized_balances_time_and_tokens_after_filtering_by_accuracy(self):
        def result(model, time, tokens, flags=(True, True, True), provider="codex"):
            return bench.build_candidate_result(
                "chief",
                bench.CandidateSpec(provider, model),
                _make_trials("chief", flags, latency_ms=time, tokens=tokens, tokens_verified=True),
            )

        fast = result("fast", 10, 100)
        balanced = result("balanced", 12, 12)
        lean = result("lean", 100, 10)
        alternatives = bench.optimize_profiles([lean, fast, balanced]).profiles
        self.assertEqual(alternatives["quality"]["chief"]["model"], "fast")
        self.assertEqual(alternatives["token_savings"]["chief"]["model"], "lean")
        self.assertEqual(alternatives["optimized"]["chief"]["model"], "balanced")

        less_accurate = result("less-accurate", 1, 1, (True, True, False), "antigravity")
        unknown = result("missing-tokens", 1, None)
        self.assertEqual(
            bench.optimize_profiles([less_accurate, unknown, balanced]).profiles["optimized"]["chief"]["model"],
            "balanced",
        )
        incomplete = bench.build_candidate_result(
            "chief", balanced.candidate, balanced.trials[:2],
        )
        self.assertNotIn("chief", bench.optimize_profiles([incomplete]).profiles["optimized"])
        for tokens in (1, 10000):
            slower_provider = result("other", 13, tokens, provider="antigravity")
            self.assertEqual(
                bench.optimize_profiles([slower_provider, balanced]).profiles["optimized"]["chief"]["model"],
                "balanced",
            )

    def test_unknown_metric_excluded_before_quality_ranking_in_token_and_economic(self):
        # Unknown 3/3 must win quality, but be eliminated BEFORE quality ranking
        # in token_savings and economic so known 2/3 wins those sets.
        unknown_3_of_3 = bench.build_candidate_result(
            "chief",
            bench.CandidateSpec("antigravity", "unknown-three-of-three"),
            _make_trials("chief", (True, True, True), tokens=None, cost_usd=None, latency_ms=100),
        )
        known_2_of_3 = bench.build_candidate_result(
            "chief",
            bench.CandidateSpec("codex", "known-two-of-three", "medium"),
            _make_trials(
                "chief",
                (True, True, False),
                tokens=400,
                cost_usd=0.04,
                latency_ms=200,
                tokens_verified=True,
                cost_verified=True,
            ),
        )
        opt = bench.optimize_profiles([unknown_3_of_3, known_2_of_3])
        self.assertEqual(opt.profiles["quality"]["chief"]["model"], "unknown-three-of-three")
        self.assertEqual(opt.profiles["token_savings"]["chief"]["model"], "known-two-of-three")
        self.assertEqual(opt.profiles["economic"]["chief"]["model"], "known-two-of-three")

    def test_all_unknown_omits_role_from_token_and_economic_only(self):
        only_unknown = bench.build_candidate_result(
            "reasoning",
            bench.CandidateSpec("codex", "all-unknown", "high"),
            _make_trials("reasoning", (True, True, True), tokens=None, cost_usd=None),
        )
        weak_known = bench.build_candidate_result(
            "debugging",
            bench.CandidateSpec("codex", "below-threshold", "low"),
            _make_trials("debugging", (True, False, False), tokens=50, cost_usd=0.001, tokens_verified=True, cost_verified=True),
        )
        opt = bench.optimize_profiles([only_unknown, weak_known])
        self.assertEqual(opt.profiles["quality"]["reasoning"]["model"], "all-unknown")
        self.assertNotIn("reasoning", opt.profiles["token_savings"])
        self.assertNotIn("reasoning", opt.profiles["economic"])
        self.assertIn("reasoning", opt.omitted_roles["token_savings"])
        self.assertIn("reasoning", opt.omitted_roles["economic"])
        for profile in bench.PROFILE_NAMES:
            self.assertNotIn("debugging", opt.profiles[profile])
            self.assertIn("debugging", opt.omitted_roles[profile])

    def test_verified_zero_counts_as_known_and_unverified_zero_is_eliminated(self):
        unverified_zero = bench.build_candidate_result(
            "execution",
            bench.CandidateSpec("antigravity", "a-unverified-zero"),
            _make_trials(
                "execution",
                (True, True, True),
                tokens=0,
                cost_usd=0.0,
                latency_ms=50,
                tokens_verified=False,
                cost_verified=False,
            ),
        )
        self.assertIsNone(unverified_zero.known_total_tokens)
        self.assertIsNone(unverified_zero.known_cost_usd)

        verified_zero = bench.build_candidate_result(
            "execution",
            bench.CandidateSpec("opencode", "opencode/free-verified"),
            _make_trials(
                "execution",
                (True, True, False),
                tokens=0,
                cost_usd=0.0,
                latency_ms=150,
                tokens_verified=True,
                cost_verified=True,
            ),
        )
        self.assertEqual(verified_zero.known_total_tokens, 0)
        self.assertEqual(verified_zero.known_cost_usd, 0.0)

        verified_pos = bench.build_candidate_result(
            "execution",
            bench.CandidateSpec("codex", "z-verified-pos", "medium"),
            _make_trials(
                "execution",
                (True, True, False),
                tokens=100,
                cost_usd=0.01,
                latency_ms=80,
                tokens_verified=True,
                cost_verified=True,
            ),
        )
        opt = bench.optimize_profiles([unverified_zero, verified_zero, verified_pos])
        # unverified_zero (3/3) still leads quality, but is eliminated before quality ranking in token/economic.
        self.assertEqual(opt.profiles["quality"]["execution"]["model"], "a-unverified-zero")
        self.assertEqual(opt.profiles["token_savings"]["execution"]["model"], "opencode/free-verified")
        self.assertEqual(opt.profiles["economic"]["execution"]["model"], "opencode/free-verified")

    def test_tie_break_is_deterministic_and_metric_validation_enforced(self):
        c1 = bench.build_candidate_result(
            "reasoning",
            bench.CandidateSpec("codex", "alpha", "medium"),
            _make_trials("reasoning", (True, True, False), tokens=100, cost_usd=0.02, latency_ms=120),
        )
        c2 = bench.build_candidate_result(
            "reasoning",
            bench.CandidateSpec("antigravity", "beta", "medium"),
            _make_trials("reasoning", (True, True, False), tokens=100, cost_usd=0.02, latency_ms=120),
        )
        self.assertEqual(
            bench.optimize_profiles([c1, c2]).profiles,
            bench.optimize_profiles([c2, c1]).profiles,
        )
        with self.assertRaises(bench.BenchmarkValidationError):
            bench.normalize_trial_metric({"case_id": "c1", "passed": True, "total_tokens": True})
        with self.assertRaises(bench.BenchmarkValidationError):
            bench.normalize_trial_metric({"case_id": "c1", "passed": True, "cost_usd": float("nan")})
        with self.assertRaises(bench.BenchmarkValidationError):
            bench.normalize_trial_metric(
                {"case_id": "c1", "passed": True, "input_tokens": 20, "output_tokens": 10, "total_tokens": 25}
            )
        derived = bench.normalize_trial_metric(
            {"case_id": "c1", "passed": True, "input_tokens": 20, "output_tokens": 10}
        )
        self.assertEqual(derived.total_tokens, 30)
        explicit_none = bench.normalize_trial_metric(
            {
                "case_id": "c1",
                "passed": True,
                "input_tokens": 80,
                "output_tokens": 20,
                "total_tokens": None,
            }
        )
        self.assertIsNone(explicit_none.total_tokens)
        self.assertIsNone(explicit_none.effective_total_tokens)
        explicit_none_dc = bench.normalize_trial_metric(
            bench.TrialMetric(
                case_id="c1",
                passed=True,
                input_tokens=80,
                output_tokens=20,
                total_tokens=None,
            )
        )
        self.assertIsNone(explicit_none_dc.total_tokens)


class BenchmarkStoreTests(unittest.TestCase):
    def test_legacy_record_can_be_optimized_with_verified_tool_roles(self):
        original = self._sample_run().to_dict()
        original["profiles"].pop("optimized")
        original["omitted_roles"].pop("optimized")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / bench.DEFAULT_STORE_FILENAME
            path.write_text(json.dumps(original), encoding="utf-8")
            legacy = bench.load_benchmark_run(path)
            self.assertNotIn("optimized", legacy.profiles)
            verified = {"computer_use": {"provider": "codex", "model": "m1", "effort": "medium"}}
            updated = bench.refresh_optimized_profile(legacy, verified_tool_roles=verified)
            bench.save_benchmark_run(path, updated)
            loaded = bench.load_benchmark_run(path)
            self.assertEqual(loaded.run_id, legacy.run_id)
            self.assertEqual(loaded.results, legacy.results)
            self.assertEqual(loaded.profiles["quality"], legacy.profiles["quality"])
            self.assertEqual(loaded.profiles["optimized"]["computer_use"], verified["computer_use"])
            self.assertEqual(bench.refresh_optimized_profile(loaded), loaded)

    def test_record_saved_before_the_listening_roles_still_loads(self):
        old = self._sample_run().to_dict()
        listening = ("sound_engineer", "video_engineer")
        old["omitted_roles"]["optimized"] = [role for role in old["omitted_roles"]["optimized"] if role not in listening]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / bench.DEFAULT_STORE_FILENAME
            path.write_text(json.dumps(old), encoding="utf-8")
            loaded = bench.load_benchmark_run(path)
            self.assertFalse(set(listening) & set(loaded.omitted_roles["optimized"]))
            refreshed = bench.refresh_optimized_profile(loaded)
            self.assertEqual(refreshed.omitted_roles["optimized"][-2:], listening)

    def test_record_saved_with_the_old_chef_name_loads_as_chief(self):
        run = bench.create_benchmark_run(
            [bench.build_candidate_result(
                "chief", bench.CandidateSpec("codex", "m1"), _make_trials("chief", (True, True, True)),
            )],
            bench.compute_catalog_fingerprint({"codex": [{"model": "m1"}]}),
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / bench.DEFAULT_STORE_FILENAME
            old = json.dumps(run.to_dict()).replace("chief", "chef")
            self.assertIn('"chef_01_plan_json"', old)
            path.write_text(old, encoding="utf-8")
            self.assertEqual(bench.load_benchmark_run(path), run)

    def _sample_run(self) -> bench.BenchmarkRun:
        fingerprint = bench.compute_catalog_fingerprint({"codex": [{"model": "m1"}]})
        results = [
            bench.build_candidate_result(
                "execution",
                bench.CandidateSpec("opencode", "opencode/big-pickle"),
                _make_trials("execution", (True, True, False), tokens=None, cost_usd=None),
            )
        ]
        return bench.create_benchmark_run(
            results,
            fingerprint,
            run_id="run-test-001",
            created_at="2026-12-21T11:00:00Z",
        )

    def test_atomic_save_fsync_and_round_trip(self):
        run = self._sample_run()
        with tempfile.TemporaryDirectory() as tmp:
            store_path = Path(tmp) / bench.DEFAULT_STORE_FILENAME
            with patch("benchmark.orchestra_benchmark.os.fsync", wraps=bench.os.fsync) as fsync_spy, \
                    patch("benchmark.orchestra_benchmark.os.replace", wraps=bench.os.replace) as replace_spy:
                saved_path = bench.save_benchmark_run(store_path, run)
            self.assertEqual(saved_path, store_path.resolve())
            self.assertGreaterEqual(fsync_spy.call_count, 1)
            self.assertEqual(replace_spy.call_count, 1)

            raw_json = json.loads(store_path.read_text(encoding="utf-8"))
            self.assertEqual(
                set(raw_json.keys()),
                {
                    "schema_version",
                    "suite_version",
                    "run_id",
                    "created_at",
                    "catalog_fingerprint",
                    "results",
                    "profiles",
                    "omitted_roles",
                },
            )
            self.assertIsNone(raw_json["results"][0]["trials"][0]["total_tokens"])
            self.assertEqual(
                raw_json["profiles"]["quality"]["execution"],
                {"provider": "opencode", "model": "opencode/big-pickle"},
            )
            self.assertEqual(bench.load_benchmark_run(store_path), run)

    def test_corrupt_store_and_wrong_schema_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            corrupt_path = Path(tmp) / bench.DEFAULT_STORE_FILENAME
            corrupt_path.write_text("{not valid json", encoding="utf-8")
            with self.assertRaises(bench.BenchmarkStoreError):
                bench.load_benchmark_run(corrupt_path)

            bad_schema_path = Path(tmp) / "bad" / bench.DEFAULT_STORE_FILENAME
            bad_schema_path.parent.mkdir()
            bad_schema_path.write_text(json.dumps({"schema_version": "99.0"}), encoding="utf-8")
            with self.assertRaises(bench.BenchmarkStoreError):
                bench.load_benchmark_run(bad_schema_path)

    def test_blocks_protected_files_other_filenames_and_symlinks(self):
        run = self._sample_run()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            protected_content = '{"keep": true}\n'
            for name in ("orchestra-role-models.json", "agy-orchestra.json"):
                real_file = tmp_dir / name
                real_file.write_text(protected_content, encoding="utf-8")

                # Direct access blocked
                for action in (
                    lambda p=real_file: bench.default_benchmark_store_path(p),
                    lambda p=real_file: bench.save_benchmark_run(p, run),
                    lambda p=real_file: bench.load_benchmark_run(p),
                ):
                    with self.assertRaises(bench.BenchmarkStoreError):
                        action()
                self.assertEqual(real_file.read_text(encoding="utf-8"), protected_content)

                # Symlink named benchmark-results.json pointing to protected file blocked
                link_dir = tmp_dir / f"link-{name}"
                link_dir.mkdir()
                symlink_path = link_dir / bench.DEFAULT_STORE_FILENAME
                symlink_path.symlink_to(real_file)
                for action in (
                    lambda p=symlink_path: bench.default_benchmark_store_path(p),
                    lambda p=symlink_path: bench.save_benchmark_run(p, run),
                    lambda p=symlink_path: bench.load_benchmark_run(p),
                ):
                    with self.assertRaises(bench.BenchmarkStoreError):
                        action()
                self.assertEqual(real_file.read_text(encoding="utf-8"), protected_content)

            # Arbitrary non-fixed filename blocked
            other_path = tmp_dir / "custom-results.json"
            with self.assertRaises(bench.BenchmarkStoreError):
                bench.save_benchmark_run(other_path, run)
            self.assertFalse(other_path.exists())


if __name__ == "__main__":
    unittest.main()
