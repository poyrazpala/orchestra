"""Offline integration tests for Stage 1C orchestra-benchmark CLI."""

from __future__ import annotations

import tests  # Must stay first: isolates settings, tools and the network.

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import benchmark.orchestra_benchmark as bench
import benchmark.orchestra_benchmark_cases as cases
import benchmark.orchestra_benchmark_cli as cli


REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_BIN = REPO_ROOT / "benchmark" / "orchestra-benchmark"


def _expected_text(case: cases.BenchmarkCase) -> str:
    return json.dumps(case.expected) if isinstance(case.expected, dict) else case.expected


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _CountingCatalogLoader:
    def __init__(self, catalogs: dict[str, list[dict]]) -> None:
        self.catalogs = catalogs
        self.calls: list[str] = []

    def __call__(self, provider: str) -> list[dict]:
        self.calls.append(provider)
        if provider not in self.catalogs:
            raise RuntimeError(f"missing catalog for {provider}")
        return [
            {"model": item["model"], "efforts": list(item.get("efforts", []))}
            for item in self.catalogs[provider]
        ]


class _FakeAdapter:
    def __init__(self, responder) -> None:
        self.responder = responder
        self.calls: list[tuple[str, bench.CandidateSpec, str, float | None]] = []

    def run_case(
        self,
        role: str,
        candidate: bench.CandidateSpec,
        case: cases.BenchmarkCase,
        *,
        timeout_seconds: float | None = None,
    ) -> bench.RawTrialResponse:
        self.calls.append((role, candidate, case.case_id, timeout_seconds))
        return self.responder(role, candidate, case, timeout_seconds)


class _BasicProtocolAdapter:
    """Adapter implementing the minimal 3-arg BenchmarkRunnerAdapter protocol."""

    def __init__(self, responder) -> None:
        self.responder = responder
        self.calls: list[tuple[str, str, str]] = []

    def run_case(
        self,
        role: str,
        candidate: bench.CandidateSpec,
        case: cases.BenchmarkCase,
    ) -> bench.RawTrialResponse:
        self.calls.append((role, candidate.candidate_id, case.case_id))
        return self.responder(role, candidate, case)


class BenchmarkCLIIntegrationTests(unittest.TestCase):
    def _base_catalogs(self) -> dict[str, list[dict]]:
        return {
            "codex": [
                {"model": "gpt-test-a", "efforts": ["high", "low", "medium"]},
                {"model": "gpt-test-b", "efforts": ["low"]},
            ],
            "antigravity": [
                {"model": "agy-test", "efforts": ["low", "medium"]},
            ],
            "opencode": [
                {"model": "open/test-model", "efforts": []},
            ],
        }

    def _seed_store(self, orchestra_home: Path, *, fingerprint: str | None = None) -> tuple[Path, str]:
        store = orchestra_home / bench.DEFAULT_STORE_FILENAME
        fp = fingerprint or bench.compute_catalog_fingerprint(
            {"codex": [{"efforts": ["low"], "model": "gpt-test-b"}]}
        )
        trials = tuple(
            bench.TrialMetric(
                case_id=cid,
                passed=True,
                reason="ok",
                input_tokens=10,
                output_tokens=5,
                total_tokens=15,
                cost_usd=0.001,
                latency_ms=100,
                tokens_verified=True,
                cost_verified=True,
            )
            for cid in cases.list_case_ids("chief")
        )
        run = bench.create_benchmark_run(
            [
                bench.CandidateResult(
                    role="chief",
                    candidate=bench.CandidateSpec(provider="codex", model="gpt-test-b", effort="low"),
                    trials=trials,
                )
            ],
            fp,
            run_id="seed-run-id",
            created_at="2026-12-21T10:00:00Z",
        )
        bench.save_benchmark_run(store, run)
        return store, store.read_text(encoding="utf-8")

    def test_preflight_failures_never_call_run_case_and_preserve_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store, seed_raw = self._seed_store(home)
            catalog_loader = _CountingCatalogLoader(self._base_catalogs())
            adapter = _FakeAdapter(lambda *a: bench.RawTrialResponse(text="ok"))

            invalid_cases = [
                # Over cap (>3 candidates)
                {
                    "chief": [
                        {"provider": "codex", "model": "gpt-test-a", "effort": "low"},
                        {"provider": "codex", "model": "gpt-test-a", "effort": "medium"},
                        {"provider": "codex", "model": "gpt-test-a", "effort": "high"},
                        {"provider": "codex", "model": "gpt-test-b", "effort": "low"},
                    ]
                },
                # Invalid role
                {"unknown_role": [{"provider": "codex", "model": "gpt-test-a", "effort": "low"}]},
                # OpenCode disallowed outside execution
                {"chief": [{"provider": "opencode", "model": "open/test-model"}]},
                # Model missing in catalog
                {"chief": [{"provider": "codex", "model": "gpt-missing", "effort": "low"}]},
                # Effort unsupported by catalog entry
                {"chief": [{"provider": "codex", "model": "gpt-test-b", "effort": "high"}]},
                # Empty candidate list
                {"chief": []},
            ]
            for payload in invalid_cases:
                with self.assertRaises(bench.BenchmarkValidationError):
                    cli.run_benchmark(
                        payload,
                        store_path=store,
                        catalog_loader=catalog_loader,
                        adapter=adapter,
                    )
            # Symlink target rejected before any run_case call
            symlink_store = home / "symlink-dir" / bench.DEFAULT_STORE_FILENAME
            symlink_store.parent.mkdir()
            symlink_store.symlink_to(store)
            with self.assertRaises(bench.BenchmarkStoreError):
                cli.run_benchmark(
                    {"chief": [{"provider": "codex", "model": "gpt-test-a", "effort": "low"}]},
                    store_path=symlink_store,
                    catalog_loader=catalog_loader,
                    adapter=adapter,
                )

            self.assertEqual(adapter.calls, [])
            self.assertEqual(store.read_text(encoding="utf-8"), seed_raw)

    def test_invalid_rates_and_duplicate_candidate_keys_rejected(self):
        invalid_rates = [
            {"currency": "EUR", "models": {}},
            {"currency": "USD", "billing": "subscription", "models": {}},
            {
                "currency": "USD",
                "models": {"codex:gpt-test-a": {"input_usd_per_1m": 1.0, "output_usd_per_1m": 2.0, "plan": "pro"}},
            },
            {
                "currency": "USD",
                "models": {"codex:gpt-test-a": {"input_usd_per_1m": -1.0, "output_usd_per_1m": 2.0}},
            },
            {
                "currency": "USD",
                "models": {"codex:gpt-test-a": {"input_usd_per_1m": True, "output_usd_per_1m": 2.0}},
            },
            {
                "currency": "USD",
                "models": {"codex:gpt-test-a": {"input_usd_per_1m": float("nan"), "output_usd_per_1m": 2.0}},
            },
            {
                "currency": "USD",
                "models": {"bad-key": {"input_usd_per_1m": 1.0, "output_usd_per_1m": 2.0}},
            },
        ]
        for raw in invalid_rates:
            with self.assertRaises(bench.BenchmarkValidationError):
                cli.validate_rates(raw)

        with tempfile.TemporaryDirectory() as tmp:
            dup_file = Path(tmp) / "candidates.json"
            dup_file.write_text(
                '{"chief":[{"provider":"codex","model":"gpt-test-a"}],'
                '"chief":[{"provider":"codex","model":"gpt-test-b"}]}',
                encoding="utf-8",
            )
            with self.assertRaises(cli.BenchmarkCLIError):
                cli.load_candidates_file(dup_file)

    def test_run_roundtrip_single_snapshot_sequential_and_show_dto(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = home / bench.DEFAULT_STORE_FILENAME
            catalog_loader = _CountingCatalogLoader(self._base_catalogs())
            rates = {
                "codex:gpt-test-a": cli.ModelRate(input_usd_per_1m=2.0, output_usd_per_1m=10.0),
            }

            def responder(role, candidate, case, timeout_seconds):
                self.assertIsNotNone(timeout_seconds)
                self.assertLessEqual(timeout_seconds, 60.0)
                if candidate.provider == "opencode":
                    return bench.RawTrialResponse(
                        text=_expected_text(case),
                        input_tokens=100,
                        output_tokens=20,
                        total_tokens=120,
                        cost_usd=0.005,
                        latency_ms=40,
                        tokens_verified=True,
                        cost_verified=True,
                    )
                return bench.RawTrialResponse(
                    text=_expected_text(case),
                    input_tokens=100,
                    output_tokens=50,
                    total_tokens=150,
                    cost_usd=None,
                    latency_ms=80,
                    tokens_verified=True,
                    cost_verified=False,
                )

            adapter = _FakeAdapter(responder)
            candidates = {
                "execution": [
                    {"provider": "codex", "model": "gpt-test-a", "effort": "low"},
                    {"provider": "opencode", "model": "open/test-model"},
                ]
            }
            run = cli.run_benchmark(
                candidates,
                rates=rates,
                store_path=store,
                catalog_loader=catalog_loader,
                adapter=adapter,
            )

            # Single catalog snapshot per referenced provider only (no antigravity fetch)
            self.assertEqual(catalog_loader.calls, ["codex", "opencode"])
            # Sequential 3 fixtures per candidate
            expected_cases = list(cases.list_case_ids("execution"))
            self.assertEqual(
                [(c[1].candidate_id, c[2]) for c in adapter.calls],
                [("codex:gpt-test-a:low", cid) for cid in expected_cases]
                + [("opencode:open/test-model:-", cid) for cid in expected_cases],
            )
            # Atomic write leaves no temp files
            self.assertEqual([p.name for p in home.iterdir()], [bench.DEFAULT_STORE_FILENAME])

            loaded = bench.load_benchmark_run(store)
            self.assertEqual(loaded.run_id, run.run_id)
            self.assertEqual(loaded.schema_version, bench.SCHEMA_VERSION)
            codex_res, opencode_res = loaded.results
            # Estimated USD from explicit user rate: (100*2 + 50*10) / 1e6 = 0.0007
            self.assertEqual(codex_res.trials[0].cost_usd, 0.0007)
            self.assertFalse(codex_res.trials[0].cost_verified)
            # Direct verified provider cost
            self.assertEqual(opencode_res.trials[0].cost_usd, 0.005)
            self.assertTrue(opencode_res.trials[0].cost_verified)

            # Offline show / show --json via actual executable
            env = os.environ.copy()
            env["ORCHESTRA_HOME"] = str(home)
            proc_json = subprocess.run(
                [sys.executable, str(CLI_BIN), "show", "--json"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(len(proc_json.stdout.strip().splitlines()), 1)
            dto = json.loads(proc_json.stdout)
            self.assertEqual(dto["schema_version"], bench.SCHEMA_VERSION)
            self.assertEqual(dto["profiles"], loaded.to_dict()["profiles"])
            self.assertEqual(dto["omitted_roles"], loaded.to_dict()["omitted_roles"])
            self.assertEqual(dto["catalog_fingerprint"], loaded.catalog_fingerprint)
            self.assertIn("not subscription cost", dto["cost_source_note"])
            sources = {entry["candidate"]["provider"]: entry["cost_source"] for entry in dto["summary"]}
            self.assertEqual(sources, {"codex": "estimated_user_rate", "opencode": "provider"})

            proc_text = subprocess.run(
                [sys.executable, str(CLI_BIN), "show"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("profiles:", proc_text.stdout)
            self.assertIn("estimated_user_rate", proc_text.stdout)
            self.assertIn("provider", proc_text.stdout)

    def test_missing_telemetry_preserves_nulls_and_sanitizes_response_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = home / bench.DEFAULT_STORE_FILENAME
            catalog_loader = _CountingCatalogLoader(self._base_catalogs())
            rates = {
                "codex:gpt-test-a": cli.ModelRate(input_usd_per_1m=2.0, output_usd_per_1m=10.0),
            }
            secret = "SECRET-RESPONSE-TOKEN-XYZ"

            def responder(role, candidate, case):
                if case.case_id == "chief_01_plan_json":
                    # Missing output/total -> keep nulls; unverified cost_usd ignored
                    return bench.RawTrialResponse(
                        text=_expected_text(case),
                        input_tokens=42,
                        output_tokens=None,
                        total_tokens=None,
                        cost_usd=9.99,
                        latency_ms=None,
                        tokens_verified=False,
                        cost_verified=False,
                    )
                if case.case_id == "chief_02_acceptance_json":
                    # Provider error containing secret must be sanitized
                    return bench.RawTrialResponse(
                        text=secret,
                        error=f"leaked {secret}",
                        input_tokens=0,
                        output_tokens=0,
                        total_tokens=0,
                        tokens_verified=False,
                    )
                # Mismatch on text fixture must not write raw response text
                return bench.RawTrialResponse(
                    text=secret,
                    input_tokens=0,
                    output_tokens=0,
                    total_tokens=0,
                    tokens_verified=False,
                )

            adapter = _BasicProtocolAdapter(responder)
            cli.run_benchmark(
                {"chief": [{"provider": "codex", "model": "gpt-test-a", "effort": "low"}]},
                rates=rates,
                store_path=store,
                catalog_loader=catalog_loader,
                adapter=adapter,
            )
            raw_disk = store.read_text(encoding="utf-8")
            self.assertNotIn(secret, raw_disk)

            loaded = bench.load_benchmark_run(store)
            t1, t2, t3 = loaded.results[0].trials
            self.assertTrue(t1.passed)
            self.assertEqual(t1.input_tokens, 42)
            self.assertIsNone(t1.output_tokens)
            self.assertIsNone(t1.total_tokens)
            self.assertIsNone(t1.cost_usd)
            self.assertIsNone(t1.latency_ms)

            self.assertFalse(t2.passed)
            self.assertEqual(t2.reason, "provider_error")
            self.assertEqual(t2.error, "provider_error")
            self.assertIsNone(t2.input_tokens)
            self.assertIsNone(t2.output_tokens)
            self.assertIsNone(t2.total_tokens)
            self.assertIsNone(t2.cost_usd)

            self.assertFalse(t3.passed)
            self.assertEqual(t3.reason, "text_mismatch")
            self.assertIsNone(t3.cost_usd)

    def test_timeout_interrupt_and_all_errors_preserve_existing_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store, seed_raw = self._seed_store(home)
            catalog_loader = _CountingCatalogLoader(self._base_catalogs())
            candidates = {"chief": [{"provider": "codex", "model": "gpt-test-a", "effort": "low"}]}

            # 1) Total monotonic deadline exceeded mid-run
            clock = _FakeClock()

            def slow_responder(role, candidate, case, timeout_seconds):
                clock.advance(400.0)
                return bench.RawTrialResponse(text=_expected_text(case))

            with self.assertRaises(cli.BenchmarkDeadlineError):
                cli.run_benchmark(
                    candidates,
                    store_path=store,
                    catalog_loader=catalog_loader,
                    adapter=_FakeAdapter(slow_responder),
                    clock=clock,
                    total_deadline_seconds=900.0,
                )
            self.assertEqual(store.read_text(encoding="utf-8"), seed_raw)

            # 2) Budget cap enforced (>900s total or >60s per call)
            with self.assertRaises(bench.BenchmarkValidationError):
                cli.run_benchmark(
                    candidates,
                    store_path=store,
                    catalog_loader=catalog_loader,
                    adapter=_FakeAdapter(slow_responder),
                    total_deadline_seconds=901.0,
                )
            with self.assertRaises(bench.BenchmarkValidationError):
                cli.run_benchmark(
                    candidates,
                    store_path=store,
                    catalog_loader=catalog_loader,
                    adapter=_FakeAdapter(slow_responder),
                    call_timeout_seconds=61.0,
                )

            # 3) KeyboardInterrupt preserves store and main() exits 130
            def interrupt_responder(role, candidate, case, timeout_seconds):
                raise KeyboardInterrupt()

            cand_file = home / "candidates.json"
            cand_file.write_text(json.dumps(candidates), encoding="utf-8")
            with (
                patch.dict(os.environ, {"ORCHESTRA_HOME": str(home)}),
                patch.object(cli, "run_benchmark", side_effect=KeyboardInterrupt()),
                patch("sys.stderr", new_callable=io.StringIO),
            ):
                self.assertEqual(cli.main(["run", str(cand_file)]), 130)
            with self.assertRaises(KeyboardInterrupt):
                cli.run_benchmark(
                    candidates,
                    store_path=store,
                    catalog_loader=catalog_loader,
                    adapter=_FakeAdapter(interrupt_responder),
                )
            self.assertEqual(store.read_text(encoding="utf-8"), seed_raw)

            # 4) All provider/adapter errors preserve existing store
            def failing_responder(role, candidate, case, timeout_seconds):
                raise RuntimeError("secret-boom")

            with self.assertRaises(cli.BenchmarkCLIError):
                cli.run_benchmark(
                    candidates,
                    store_path=store,
                    catalog_loader=catalog_loader,
                    adapter=_FakeAdapter(failing_responder),
                )
            self.assertEqual(store.read_text(encoding="utf-8"), seed_raw)

            # 5) A spent quota ends the run instead of becoming failed trials of the models
            def limited_responder(role, candidate, case, timeout_seconds):
                if case.case_id != cases.list_case_ids("chief")[-1]:
                    return bench.RawTrialResponse(text=_expected_text(case))
                raise bench.ProviderLimitError("codex reached its usage limit.")

            with self.assertRaises(bench.ProviderLimitError):
                cli.run_benchmark(
                    candidates,
                    store_path=store,
                    catalog_loader=catalog_loader,
                    adapter=_FakeAdapter(limited_responder),
                )
            self.assertEqual(store.read_text(encoding="utf-8"), seed_raw)
            with (
                patch.object(cli, "run_benchmark", side_effect=bench.ProviderLimitError("usage limit")),
                patch("sys.stderr", new_callable=io.StringIO) as stderr,
            ):
                self.assertEqual(cli.main(["run", str(cand_file)]), 1)
            self.assertIn("usage limit", stderr.getvalue())

    def test_check_catalog_is_order_stable_and_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = home / bench.DEFAULT_STORE_FILENAME
            role_file = home / "orchestra-role-models.json"
            role_raw = '{"chief":{"provider":"codex","model":"gpt-test-b"}}\n'
            role_file.write_text(role_raw, encoding="utf-8")

            ordered_loader = _CountingCatalogLoader(
                {
                    "codex": [
                        {"model": "gpt-test-a", "efforts": ["low", "high"]},
                        {"model": "gpt-test-b", "efforts": ["low"]},
                    ],
                }
            )
            cli.run_benchmark(
                {"chief": [{"provider": "codex", "model": "gpt-test-a", "effort": "low"}]},
                store_path=store,
                catalog_loader=ordered_loader,
                adapter=_FakeAdapter(lambda r, c, case, t: bench.RawTrialResponse(text=_expected_text(case))),
            )
            saved_raw = store.read_text(encoding="utf-8")

            # Reordered models & efforts -> same fingerprint
            reordered_loader = _CountingCatalogLoader(
                {
                    "codex": [
                        {"model": "gpt-test-b", "efforts": ["low"]},
                        {"model": "gpt-test-a", "efforts": ["high", "low"]},
                    ],
                }
            )
            same = cli.check_catalog(store_path=store, catalog_loader=reordered_loader)
            self.assertTrue(same.matched)
            self.assertEqual(reordered_loader.calls, ["codex"])

            # New model added -> mismatch, exit 1 via main(), no file modified
            changed_loader = _CountingCatalogLoader(
                {
                    "codex": [
                        {"model": "gpt-test-a", "efforts": ["low", "high"]},
                        {"model": "gpt-test-b", "efforts": ["low"]},
                        {"model": "gpt-new", "efforts": ["medium"]},
                    ],
                }
            )
            diff = cli.check_catalog(store_path=store, catalog_loader=changed_loader)
            self.assertFalse(diff.matched)
            self.assertNotEqual(diff.saved_fingerprint, diff.current_fingerprint)

            with (
                patch.dict(os.environ, {"ORCHESTRA_HOME": str(home)}),
                patch.object(cli.providers, "model_options", changed_loader),
                patch("sys.stdout", new_callable=io.StringIO) as buf,
            ):
                code = cli.main(["check-catalog"])
            self.assertEqual(code, 1)
            self.assertIn("catalog: changed", buf.getvalue())
            self.assertEqual(store.read_text(encoding="utf-8"), saved_raw)
            self.assertEqual(role_file.read_text(encoding="utf-8"), role_raw)

    def test_real_adapter_reuses_single_catalog_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = home / bench.DEFAULT_STORE_FILENAME
            catalog_loader = _CountingCatalogLoader(self._base_catalogs())

            def fake_run_case(self_adapter, role, candidate, case, *, timeout_seconds=None):
                self.assertIsNotNone(timeout_seconds)
                self.assertLessEqual(timeout_seconds, 60.0)
                return bench.RawTrialResponse(text=_expected_text(case), latency_ms=5)

            with patch.object(cli.ProviderBenchmarkAdapter, "run_case", fake_run_case):
                # Prove ProviderBenchmarkAdapter itself only calls the snapshot loader once
                run = cli.run_benchmark(
                    {
                        "chief": [
                            {"provider": "codex", "model": "gpt-test-a", "effort": "low"},
                            {"provider": "codex", "model": "gpt-test-b", "effort": "low"},
                        ]
                    },
                    store_path=store,
                    catalog_loader=catalog_loader,
                )
            self.assertEqual(catalog_loader.calls, ["codex"])
            self.assertEqual(len(run.results), 2)
            self.assertTrue(all(r.eligible for r in run.results))

    def test_cli_run_with_rates_file_and_offline_show(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cand_file = home / "candidates.json"
            rates_file = home / "rates.json"
            cand_file.write_text(
                json.dumps({"chief": [{"provider": "codex", "model": "gpt-test-a", "effort": "low"}]}),
                encoding="utf-8",
            )
            rates_file.write_text(
                json.dumps(
                    {
                        "currency": "USD",
                        "models": {
                            "codex:gpt-test-a": {
                                "input_usd_per_1m": 1.0,
                                "output_usd_per_1m": 4.0,
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            catalog_loader = _CountingCatalogLoader(self._base_catalogs())
            adapter = _FakeAdapter(
                lambda r, c, case, t: bench.RawTrialResponse(
                    text=_expected_text(case),
                    input_tokens=500,
                    output_tokens=250,
                    total_tokens=750,
                    tokens_verified=True,
                )
            )
            with (
                patch.dict(os.environ, {"ORCHESTRA_HOME": str(home)}),
                patch.object(cli.providers, "model_options", catalog_loader),
                patch.object(cli, "ProviderBenchmarkAdapter", return_value=adapter),
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                code = cli.main(["run", str(cand_file), "--rates", str(rates_file)])
            self.assertEqual(code, 0)
            self.assertIn("estimated_user_rate", out.getvalue())

            # show works strictly offline even if providers.model_options blows up
            with (
                patch.dict(os.environ, {"ORCHESTRA_HOME": str(home)}),
                patch.object(cli.providers, "model_options", side_effect=AssertionError("offline!")),
                patch("sys.stdout", new_callable=io.StringIO) as show_out,
            ):
                code = cli.main(["show", "--json"])
            self.assertEqual(code, 0)
            dto = json.loads(show_out.getvalue())
            # (500*1 + 250*4)/1e6 = 0.0015 per trial * 3 = 0.0045
            self.assertEqual(dto["summary"][0]["cost_usd"], 0.0045)
            self.assertEqual(dto["summary"][0]["cost_source"], "estimated_user_rate")


if __name__ == "__main__":
    unittest.main()
