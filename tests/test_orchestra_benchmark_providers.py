"""Offline unit tests for Stage 1B isolated benchmark provider adapter."""

from __future__ import annotations

import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from benchmark.orchestra_benchmark import (
    BenchmarkValidationError,
    CandidateSpec,
    ProviderLimitError,
    RawTrialResponse,
    TrialMetric,
    build_candidate_result,
    normalize_trial_metric,
    optimize_profiles,
)
from benchmark.orchestra_benchmark_cases import BenchmarkCase, list_case_ids
from benchmark.orchestra_benchmark_cli import _sanitize_error
import benchmark.orchestra_benchmark_providers as bp


class _FakePipe:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _FakeClock:
    def __init__(self, values: list[float]) -> None:
        self._values = list(values)
        self._last = values[-1] if values else 0.0

    def __call__(self) -> float:
        if self._values:
            self._last = self._values.pop(0)
        return self._last


class _FakeProcess:
    def __init__(
        self,
        *,
        pid: int = 4242,
        returncode: int | None = 0,
        stdout: str = "",
        stderr: str = "",
        communicate_error: BaseException | None = None,
        wait_errors: list[BaseException] | None = None,
        on_communicate=None,
    ) -> None:
        self.pid = pid
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self._communicate_error = communicate_error
        self._wait_errors = list(wait_errors or [])
        self._on_communicate = on_communicate
        self.stdin = _FakePipe()
        self.stdout = _FakePipe()
        self.stderr = _FakePipe()
        self.wait_calls: list[float | None] = []
        self.terminated = False
        self.killed = False
        self.communicate_timeout: float | None = None
        self.communicate_input: str | None = None

    def communicate(self, input: str | None = None, timeout: float | None = None) -> tuple[str, str]:
        self.communicate_input = input
        self.communicate_timeout = timeout
        if self._on_communicate is not None:
            self._on_communicate()
        if self._communicate_error is not None:
            raise self._communicate_error
        return self._stdout, self._stderr

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        self.wait_calls.append(timeout)
        if self._wait_errors:
            raise self._wait_errors.pop(0)
        if self.returncode is None:
            self.returncode = -9
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True


def _sample_case() -> BenchmarkCase:
    return BenchmarkCase(
        case_id="sample_secret_case",
        role="execution",
        prompt="Return ONLY the synthetic word ok.",
        expected="SECRET_EXPECTED_SENTINEL_12345",
    )


def _sample_catalog(provider: str) -> list[dict]:
    if provider == "codex":
        return [
            {"model": "gpt-5-codex", "efforts": ["low", "medium", "high"]},
            {"model": "gpt-5-mini", "efforts": []},
        ]
    if provider == "antigravity":
        return [
            {"model": "gemini-4-neon-high", "efforts": []},
            {"model": "gemini-pro-v2", "efforts": ["low", "medium", "high"]},
        ]
    if provider == "claude":
        return [{"model": "sonnet", "efforts": ["low", "high"]}]
    return [
        {"model": "opencode/big-pickle", "efforts": []},
    ]


class BenchmarkProviderValidationTests(unittest.TestCase):
    def test_startup_is_lazy_and_does_not_probe_providers(self):
        calls: list[str] = []

        def fail_loader(provider: str):
            calls.append(f"catalog:{provider}")
            raise AssertionError("should not load catalog on init")

        def fail_exec(provider: str):
            calls.append(f"exec:{provider}")
            raise AssertionError("should not resolve executable on init")

        def fail_popen(*args, **kwargs):
            calls.append("popen")
            raise AssertionError("should not spawn process on init")

        adapter = bp.ProviderBenchmarkAdapter(
            catalog_loader=fail_loader,
            executable_resolver=fail_exec,
            popen_factory=fail_popen,
        )
        self.assertEqual(adapter.timeout_seconds, 60.0)
        self.assertEqual(calls, [])

    def test_timeout_validation_and_shorter_override(self):
        for bad in (0, -1, float("nan"), float("inf"), True):
            with self.assertRaises(BenchmarkValidationError):
                bp.ProviderBenchmarkAdapter(timeout_seconds=bad)  # type: ignore[arg-type]

        captured: dict = {}

        def fake_popen(args, **kwargs):
            captured["args"] = list(args)
            proc = _FakeProcess(
                stdout=json.dumps({"status": "SUCCESS", "response": "ok"}),
            )
            captured["proc"] = proc
            return proc

        adapter = bp.ProviderBenchmarkAdapter(
            timeout_seconds=12.5,
            catalog_loader=_sample_catalog,
            executable_resolver=lambda p: f"/bin/{p}",
            popen_factory=fake_popen,
            clock=_FakeClock([10.0, 10.0, 10.25]),
        )
        resp = adapter.run_case(
            "execution",
            CandidateSpec("antigravity", "gemini-4-neon-high"),
            _sample_case(),
            timeout_seconds=3.5,
        )
        self.assertEqual(resp.text, "ok")
        self.assertEqual(resp.latency_ms, 250)
        self.assertEqual(captured["proc"].communicate_timeout, 3.5)
        self.assertIn("--print-timeout", captured["args"])
        idx = captured["args"].index("--print-timeout")
        self.assertEqual(captured["args"][idx + 1], "4s")

    def test_exact_catalog_model_and_effort_validation_and_caching(self):
        loads: list[str] = []
        spawns: list[list[str]] = []

        def catalog(provider: str):
            loads.append(provider)
            return _sample_catalog(provider)

        def fake_popen(args, **kwargs):
            spawns.append(list(args))
            return _FakeProcess(stdout=json.dumps({"status": "SUCCESS", "response": "ok"}))

        adapter = bp.ProviderBenchmarkAdapter(
            catalog_loader=catalog,
            executable_resolver=lambda p: f"/bin/{p}",
            popen_factory=fake_popen,
        )
        case = _sample_case()

        # Unknown model, alias, case mismatch, unsupported effort, pinned effort
        bad_specs = [
            ("codex", CandidateSpec("codex", "gpt-5-codex-alias", "medium")),
            ("codex", CandidateSpec("codex", "gpt-5-codex", "ultra")),
            ("codex", CandidateSpec("codex", "gpt-5-mini", "low")),
            ("antigravity", CandidateSpec("antigravity", "gemini-4-neon-high", "high")),
            ("antigravity", CandidateSpec("antigravity", "Gemini Pro", "high")),
            ("antigravity", CandidateSpec("antigravity", "gemini-pro-v2", "xhigh")),
            ("opencode", CandidateSpec("opencode", "opencode/big-pickle", "low")),
        ]
        for _, spec in bad_specs:
            with self.assertRaises(BenchmarkValidationError):
                adapter.run_case("execution", spec, case)

        # OpenCode restricted to execution role only
        with self.assertRaises(BenchmarkValidationError):
            adapter.run_case("reasoning", CandidateSpec("opencode", "opencode/big-pickle"), case)

        self.assertEqual(spawns, [])

        # Valid call reuses cached antigravity catalog
        adapter.run_case("execution", CandidateSpec("antigravity", "gemini-4-neon-high"), case)
        adapter.run_case("execution", CandidateSpec("antigravity", "gemini-4-neon-high"), case)
        self.assertEqual(loads.count("antigravity"), 1)
        self.assertEqual(len(spawns), 2)

    def test_defaults_reuse_providers_module_helpers(self):
        captured: dict = {}

        def fake_popen(args, **kwargs):
            captured["args"] = list(args)
            return _FakeProcess(stdout=json.dumps({"status": "SUCCESS", "response": "ok"}))

        adapter = bp.ProviderBenchmarkAdapter(popen_factory=fake_popen)
        with patch("core.providers.model_options", side_effect=_sample_catalog) as mock_models, \
                patch("core.providers._executable", return_value="/fake/agy") as mock_exec:
            resp = adapter.run_case(
                "execution",
                CandidateSpec("antigravity", "gemini-4-neon-high"),
                _sample_case(),
            )
        mock_models.assert_called_once_with("antigravity")
        mock_exec.assert_called_once_with("antigravity")
        self.assertIn("/fake/agy", captured["args"])
        self.assertEqual(resp.text, "ok")


class CodexAdapterTests(unittest.TestCase):
    def test_codex_isolated_read_only_flags_no_expected_and_usage(self):
        case = _sample_case()
        captured: dict = {}
        repo_root = Path(__file__).resolve().parent.parent

        def fake_popen(args, **kwargs):
            captured["args"] = list(args)
            captured["cwd"] = Path(kwargs["cwd"])
            captured["cwd_exists_during_run"] = captured["cwd"].is_dir()
            captured["start_new_session"] = kwargs.get("start_new_session")
            idx = captured["args"].index("--output-last-message")
            out_path = Path(captured["args"][idx + 1])

            def write_last():
                out_path.write_text("final-codex-answer\n", encoding="utf-8")

            stdout = "\n".join(
                [
                    json.dumps({"type": "thread.started"}),
                    json.dumps(
                        {
                            "type": "turn.completed",
                            "usage": {
                                "input_tokens": 110,
                                "cached_input_tokens": 20,
                                "output_tokens": 45,
                            },
                        }
                    ),
                ]
            )
            proc = _FakeProcess(stdout=stdout, on_communicate=write_last)
            captured["proc"] = proc
            return proc

        adapter = bp.ProviderBenchmarkAdapter(
            catalog_loader=_sample_catalog,
            executable_resolver=lambda _: "/fake/codex",
            popen_factory=fake_popen,
            clock=_FakeClock([1.0, 1.0, 1.35]),
        )
        resp = adapter.run_case("execution", CandidateSpec("codex", "gpt-5-codex", "high"), case)

        self.assertIsInstance(resp, RawTrialResponse)
        self.assertEqual(resp.text, "final-codex-answer")
        self.assertEqual(resp.input_tokens, 110)
        self.assertEqual(resp.output_tokens, 45)
        self.assertEqual(resp.total_tokens, 155)
        self.assertTrue(resp.tokens_verified)
        self.assertIsNone(resp.cost_usd)
        self.assertFalse(resp.cost_verified)
        self.assertEqual(resp.latency_ms, 350)
        self.assertIsNone(resp.error)

        args = captured["args"]
        self.assertTrue(captured["start_new_session"])
        self.assertTrue(captured["cwd_exists_during_run"])
        self.assertNotEqual(captured["cwd"].resolve(), repo_root)
        self.assertFalse(captured["cwd"].exists())
        self.assertIn("--ephemeral", args)
        self.assertIn("--ignore-user-config", args)
        self.assertIn("--json", args)
        self.assertIn("--output-last-message", args)
        self.assertEqual(args[args.index("--sandbox") + 1], "read-only")
        off = {args[index + 1] for index, arg in enumerate(args) if arg == "--disable"}
        self.assertLessEqual({"shell_tool", "unified_exec", "code_mode_host", "apps", "multi_agent"}, off)
        self.assertIn('web_search="disabled"', args)
        self.assertIn("--no-subagents", args)
        self.assertEqual(args[args.index("--model") + 1], "gpt-5-codex")
        self.assertIn('model_reasoning_effort="high"', args)
        for forbidden in ("workspace-write", "--approve-for-me", "--dangerously-bypass-approvals-and-sandbox", "--trust"):
            self.assertNotIn(forbidden, args)
        self.assertEqual(captured["proc"].communicate_input, case.prompt)
        self.assertNotIn(case.expected, " ".join(args))
        self.assertNotIn(case.expected, captured["proc"].communicate_input)

    def test_codex_partial_zero_malformed_usage_and_sanitized_error(self):
        case = _sample_case()

        def make_adapter(stdout: str, *, returncode: int = 0, stderr: str = "", write_text: str = "ok"):
            def fake_popen(args, **kwargs):
                out_path = Path(args[args.index("--output-last-message") + 1])

                def write_last():
                    out_path.write_text(write_text, encoding="utf-8")

                return _FakeProcess(
                    returncode=returncode,
                    stdout=stdout,
                    stderr=stderr,
                    on_communicate=write_last,
                )

            return bp.ProviderBenchmarkAdapter(
                catalog_loader=_sample_catalog,
                executable_resolver=lambda _: "/fake/codex",
                popen_factory=fake_popen,
            )

        spec = CandidateSpec("codex", "gpt-5-codex", "low")

        # Partial usage
        r_partial = make_adapter(
            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 50}})
        ).run_case("execution", spec, case)
        self.assertEqual((r_partial.input_tokens, r_partial.output_tokens, r_partial.total_tokens), (50, None, None))
        self.assertFalse(r_partial.tokens_verified)

        # Suspicious zero usage
        r_zero = make_adapter(
            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 0, "output_tokens": 0}})
        ).run_case("execution", spec, case)
        self.assertEqual((r_zero.input_tokens, r_zero.output_tokens, r_zero.total_tokens), (None, None, None))
        self.assertFalse(r_zero.tokens_verified)

        # Malformed JSONL usage
        r_bad = make_adapter("not-json\n{\"type\":\"turn.completed\",\"usage\":\"oops\"}").run_case(
            "execution", spec, case
        )
        self.assertEqual(r_bad.text, "ok")
        self.assertIsNone(r_bad.total_tokens)
        self.assertFalse(r_bad.tokens_verified)

        # Provider failure must not leak stderr/stdout
        r_err = make_adapter(
            "SECRET_STDOUT_TOKEN", returncode=2, stderr="SECRET_STDERR_KEY=xyz"
        ).run_case("execution", spec, case)
        self.assertEqual(r_err.text, "")
        self.assertIsNotNone(r_err.error)
        self.assertNotIn("SECRET_STDERR_KEY", r_err.error or "")
        self.assertNotIn("SECRET_STDOUT_TOKEN", r_err.error or "")


class AntigravityAdapterTests(unittest.TestCase):
    def test_agy_flags_no_expected_and_ambiguous_usage_stays_null(self):
        case = _sample_case()
        captured: dict = {}

        def fake_popen(args, **kwargs):
            captured["args"] = list(args)
            captured["cwd"] = Path(kwargs["cwd"])
            captured["env"] = kwargs["env"]
            captured["start_new_session"] = kwargs.get("start_new_session")
            payload = {
                "status": "SUCCESS",
                "response": "agy-answer",
                "usage": {
                    "input_tokens": 80,
                    "output_tokens": 20,
                    "thinking_tokens": 35,
                    "reasoning_tokens": 10,
                },
            }
            return _FakeProcess(stdout=json.dumps(payload))

        adapter = bp.ProviderBenchmarkAdapter(
            catalog_loader=_sample_catalog,
            executable_resolver=lambda _: "/fake/agy",
            popen_factory=fake_popen,
        )
        resp = adapter.run_case("execution", CandidateSpec("antigravity", "gemini-pro-v2", "medium"), case)

        self.assertEqual(resp.text, "agy-answer")
        self.assertEqual(resp.input_tokens, 80)
        self.assertEqual(resp.output_tokens, 20)
        self.assertIsNone(resp.total_tokens)
        self.assertFalse(resp.tokens_verified)
        self.assertIsNone(resp.error)

        args = captured["args"]
        self.assertTrue(captured["start_new_session"])
        self.assertFalse(captured["cwd"].exists())
        self.assertEqual(args[args.index("--mode") + 1], "plan")
        self.assertIn("--sandbox", args)
        self.assertIn("--disable-slash-commands", args)
        self.assertEqual(args[args.index("--output-format") + 1], "json")
        self.assertEqual(args[args.index("--model") + 1], "gemini-pro-v2")
        self.assertEqual(args[args.index("--effort") + 1], "medium")
        self.assertEqual(args[-2:], ["-p", case.prompt])
        self.assertIn("--no-server", args)
        for forbidden in ("auto", "accept-edits", "--dangerously-skip-permissions"):
            self.assertNotIn(forbidden, args)
        self.assertNotIn(case.expected, " ".join(args))
        # An open permission request ends a headless turn with an empty answer; a refusal does not.
        self.assertEqual(json.loads(args[args.index("--settings") + 1]), {
            "permissions": {"allow": [], "ask": [], "deny": ["command(*)", "read_file(*)"]},
        })
        # The /model hook must leave benchmark calls alone.
        self.assertEqual(captured["env"]["ORCHESTRA_TASK"], "1")
        self.assertEqual(captured["env"]["HOME"], os.environ["HOME"])

    def test_agy_explicit_total_and_error_sanitization(self):
        case = _sample_case()
        spec = CandidateSpec("antigravity", "gemini-4-neon-high")

        def run_with(stdout: str, *, returncode: int = 0, stderr: str = "") -> RawTrialResponse:
            adapter = bp.ProviderBenchmarkAdapter(
                catalog_loader=_sample_catalog,
                executable_resolver=lambda _: "/fake/agy",
                popen_factory=lambda *a, **kw: _FakeProcess(
                    returncode=returncode, stdout=stdout, stderr=stderr
                ),
            )
            return adapter.run_case("execution", spec, case)

        r_ok = run_with(
            json.dumps(
                {
                    "status": "SUCCESS",
                    "response": "ok",
                    "usage": {"input_tokens": 60, "output_tokens": 40, "thinking_tokens": 20, "total_tokens": 120},
                }
            )
        )
        self.assertEqual(r_ok.total_tokens, 120)
        self.assertTrue(r_ok.tokens_verified)

        # Inconsistent explicit total rejected
        r_bad_total = run_with(
            json.dumps(
                {
                    "status": "SUCCESS",
                    "response": "ok",
                    "usage": {"input_tokens": 60, "output_tokens": 40, "total_tokens": 50},
                }
            )
        )
        self.assertIsNone(r_bad_total.total_tokens)
        self.assertFalse(r_bad_total.tokens_verified)

        # Error status must not dump provider error text
        r_err = run_with(
            json.dumps({"status": "FAILED", "error": "SECRET_PROVIDER_TRACEBACK"}),
            returncode=1,
            stderr="SECRET_STDERR",
        )
        self.assertEqual(r_err.text, "")
        self.assertIsNotNone(r_err.error)
        self.assertNotIn("SECRET_PROVIDER_TRACEBACK", r_err.error or "")
        self.assertNotIn("SECRET_STDERR", r_err.error or "")

        # Malformed JSON
        r_json = run_with("{not-json")
        self.assertEqual(r_json.text, "")
        self.assertIsNotNone(r_json.error)


class OpenCodeAdapterTests(unittest.TestCase):
    def test_opencode_deny_config_no_auto_no_expected_and_verified_cost(self):
        case = _sample_case()
        captured: dict = {}

        def fake_popen(args, **kwargs):
            captured["args"] = list(args)
            captured["env"] = dict(kwargs["env"])
            captured["cwd"] = Path(kwargs["cwd"])
            captured["start_new_session"] = kwargs.get("start_new_session")
            stdout = "\n".join(
                [
                    json.dumps({"type": "text", "part": {"text": "hello "}}),
                    json.dumps(
                        {
                            "type": "step_finish",
                            "part": {
                                "cost": 0.0125,
                                "currency": "USD",
                                "tokens": {"input": 40, "output": 10, "total": 50},
                            },
                        }
                    ),
                    json.dumps({"type": "text", "part": {"text": "world"}}),
                    json.dumps(
                        {
                            "type": "step_finish",
                            "part": {
                                "cost": 0.0075,
                                "currency": "USD",
                                "tokens": {"input": 20, "output": 5, "total": 25},
                            },
                        }
                    ),
                ]
            )
            return _FakeProcess(stdout=stdout)

        adapter = bp.ProviderBenchmarkAdapter(
            catalog_loader=_sample_catalog,
            executable_resolver=lambda _: "/fake/opencode",
            popen_factory=fake_popen,
        )
        resp = adapter.run_case("execution", CandidateSpec("opencode", "opencode/big-pickle"), case)

        self.assertEqual(resp.text, "hello world")
        self.assertEqual(resp.input_tokens, 60)
        self.assertEqual(resp.output_tokens, 15)
        self.assertEqual(resp.total_tokens, 75)
        self.assertTrue(resp.tokens_verified)
        self.assertEqual(resp.cost_usd, 0.02)
        self.assertTrue(resp.cost_verified)
        self.assertIsNone(resp.error)

        args = captured["args"]
        self.assertTrue(captured["start_new_session"])
        self.assertFalse(captured["cwd"].exists())
        self.assertEqual(args[args.index("--format") + 1], "json")
        self.assertIn("--archived", args)
        # Without this flag a shared background server does the work and ignores the deny rules.
        self.assertIn("--standalone", args)
        self.assertNotIn("--auto", args)
        self.assertNotIn("--effort", args)
        self.assertEqual(args[-1], case.prompt)
        self.assertNotIn(case.expected, " ".join(args))

        deny_cfg = json.loads(captured["env"]["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual(
            deny_cfg["permissions"],
            [{"action": "*", "resource": "*", "effect": "deny"}],
        )
        self.assertEqual(
            deny_cfg["policies"],
            [{"action": "tool.use", "resource": "*", "effect": "deny"}],
        )

    def test_opencode_unverified_cost_zero_tokens_and_error_sanitization(self):
        case = _sample_case()
        spec = CandidateSpec("opencode", "opencode/big-pickle")

        def run_with(stdout: str, *, returncode: int = 0, stderr: str = "") -> RawTrialResponse:
            adapter = bp.ProviderBenchmarkAdapter(
                catalog_loader=_sample_catalog,
                executable_resolver=lambda _: "/fake/opencode",
                popen_factory=lambda *a, **kw: _FakeProcess(
                    returncode=returncode, stdout=stdout, stderr=stderr
                ),
            )
            return adapter.run_case("execution", spec, case)

        # Bare cost (no currency) + zero tokens must stay null/unverified
        r_unverified = run_with(
            "\n".join(
                [
                    json.dumps({"type": "text", "part": {"text": "ok"}}),
                    json.dumps(
                        {
                            "type": "step_finish",
                            "part": {"cost": 0.05, "tokens": {"input": 0, "output": 0, "total": 0}},
                        }
                    ),
                ]
            )
        )
        self.assertIsNone(r_unverified.cost_usd)
        self.assertFalse(r_unverified.cost_verified)
        self.assertIsNone(r_unverified.total_tokens)
        self.assertFalse(r_unverified.tokens_verified)

        # Non-USD currency and zero USD cost rejected
        r_eur = run_with(
            "\n".join(
                [
                    json.dumps({"type": "text", "part": {"text": "ok"}}),
                    json.dumps({"type": "step_finish", "part": {"cost": 0.05, "currency": "EUR"}}),
                ]
            )
        )
        self.assertIsNone(r_eur.cost_usd)
        self.assertFalse(r_eur.cost_verified)

        r_zero_usd = run_with(
            "\n".join(
                [
                    json.dumps({"type": "text", "part": {"text": "ok"}}),
                    json.dumps({"type": "step_finish", "part": {"cost": 0.0, "currency": "USD"}}),
                ]
            )
        )
        self.assertIsNone(r_zero_usd.cost_usd)
        self.assertFalse(r_zero_usd.cost_verified)

        # Error event must not leak raw error text
        r_err = run_with(
            json.dumps({"type": "error", "error": {"message": "SECRET_OPENCODE_TOKEN"}}),
            stderr="SECRET_STDERR",
        )
        self.assertEqual(r_err.text, "")
        self.assertIsNotNone(r_err.error)
        self.assertNotIn("SECRET_OPENCODE_TOKEN", r_err.error or "")
        self.assertNotIn("SECRET_STDERR", r_err.error or "")


class UsageLimitTests(unittest.TestCase):
    """A spent quota says nothing about the model, so it must not become a failed trial."""

    CODEX = {"type": "turn.failed", "error": {"message": "You\u2019ve hit your usage limit. Upgrade to Pro"}}
    OPENCODE = {"type": "error", "error": {"type": "provider.free-limit", "message": "Free usage limit reached."}}
    CLAUDE = {"is_error": True, "api_error_status": 429, "result": "Fable 5.2 requires usage credits."}

    def run_with(self, provider: str, model: str, **process) -> RawTrialResponse:
        adapter = bp.ProviderBenchmarkAdapter(
            catalog_loader=_sample_catalog, executable_resolver=lambda _: "/fake/tool",
            popen_factory=lambda *a, **kw: _FakeProcess(**process),
        )
        return adapter.run_case("execution", CandidateSpec(provider, model), _sample_case())

    def test_limit_messages_of_every_provider_stop_the_benchmark(self):
        for provider, model, process in (
            ("codex", "gpt-5-mini", {"returncode": 1, "stdout": json.dumps(self.CODEX)}),
            ("codex", "gpt-5-mini", {"returncode": 0, "stdout": json.dumps(self.CODEX)}),
            ("antigravity", "gemini-4-neon-high",
             {"returncode": 1, "stdout": json.dumps({"status": "ERROR", "error": "RESOURCE_EXHAUSTED: quota"})}),
            ("antigravity", "gemini-4-neon-high", {"returncode": 1, "stderr": "HTTP 429 Too Many Requests"}),
            ("opencode", "opencode/big-pickle", {"returncode": 1, "stdout": json.dumps(self.OPENCODE)}),
            ("claude", "sonnet", {"returncode": 1, "stdout": json.dumps(self.CLAUDE)}),
            ("claude", "sonnet", {"returncode": 0, "stdout": json.dumps(self.CLAUDE)}),
        ):
            with self.subTest(provider=provider, process=process), \
                    self.assertRaisesRegex(ProviderLimitError, provider):
                self.run_with(provider, model, **process)

    def test_other_errors_and_answers_that_mention_a_limit_are_ordinary_results(self):
        response = self.run_with("codex", "gpt-5-mini", returncode=1, stderr="model not found (code 14290)")
        self.assertEqual(response.error, "codex exited with code 1")
        answer = json.dumps({"status": "SUCCESS", "response": "The rate limit is 429 per hour."})
        self.assertIsNone(self.run_with("antigravity", "gemini-4-neon-high", stdout=answer).error)


class GlobalInstructionsTests(unittest.TestCase):
    """The user's own instruction files would change the answers of Codex and Antigravity."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve() / 'Ev "ö'
        environment = patch.dict(os.environ, **tests.home(self.home), CODEX_HOME=str(self.home / "codex"))
        environment.start()
        self.addCleanup(environment.stop)

    def call(self, provider, model):
        seen = []

        def fake_popen(args, **_):
            seen.extend(args)
            return _FakeProcess()

        bp.ProviderBenchmarkAdapter(
            catalog_loader=_sample_catalog, executable_resolver=lambda _: "/fake/tool", popen_factory=fake_popen,
        ).run_case("execution", CandidateSpec(provider, model, "high"), _sample_case())
        return seen

    def test_only_codex_and_antigravity_run_behind_the_sandbox(self):
        candidates = (("codex", "gpt-5-codex"), ("antigravity", "gemini-pro-v2"), ("claude", "sonnet"))
        with patch.object(bp, "SANDBOX_EXEC", os.path.realpath(__file__)):
            hidden = [self.call(*candidate) for candidate in candidates]
        self.assertEqual([args.index("/fake/tool") for args in hidden], [3, 3, 0])
        self.assertIn("AGENTS.override.md", hidden[0][2])
        self.assertIn("GEMINI.md", hidden[1][2])
        with patch.object(bp, "SANDBOX_EXEC", str(self.home / "missing")):  # As on Linux and Windows.
            self.assertEqual([self.call(*candidate)[0] for candidate in candidates], ["/fake/tool"] * 3)

    @unittest.skipUnless(os.path.exists(bp.SANDBOX_EXEC), "only macOS has sandbox-exec")
    def test_the_tool_cannot_read_them_and_reads_everything_else(self):
        for provider, folder, name in (("codex", "codex", "AGENTS.md"), ("antigravity", ".gemini/config", "GEMINI.md")):
            with self.subTest(provider=provider):
                folder = self.home / folder
                folder.mkdir(parents=True)
                (folder / "settings").write_text("open")
                (folder / "notes.md").write_text("secret")
                (folder / name).symlink_to(folder / "notes.md")
                read = lambda path: subprocess.run(
                    bp._without_instructions(provider, ["/bin/cat", str(path)]), capture_output=True, text=True).stdout
                self.assertEqual((read(folder / name), read(folder / "settings")), ("", "open"))


class ClaudeAdapterTests(unittest.TestCase):
    USAGE = {"input_tokens": 2, "cache_creation_input_tokens": 1905, "cache_read_input_tokens": 649, "output_tokens": 17}

    def answer(self, *, returncode=0, stdout=None, **payload):
        captured = {}

        def fake_popen(args, **kwargs):
            captured.update(kwargs, args=list(args), process=_FakeProcess(
                returncode=returncode, stdout=json.dumps(payload) if stdout is None else stdout))
            return captured["process"]

        adapter = bp.ProviderBenchmarkAdapter(
            catalog_loader=_sample_catalog, executable_resolver=lambda _: "/fake/claude", popen_factory=fake_popen,
        )
        return adapter.run_case("execution", CandidateSpec("claude", "sonnet", "high"), _sample_case()), captured

    def test_a_call_has_no_tools_and_none_of_the_users_settings(self):
        with patch.dict(os.environ, {"CLAUDE_CODE_EFFORT_LEVEL": "max"}):
            _, call = self.answer(result="ok", usage=self.USAGE)
        args = call["args"]
        for flag in ("-p", "--restricted", "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"):
            self.assertIn(flag, args)
        for flag, value in (("--tools", ""), ("--permission-mode", "dontAsk"), ("--permission-prompts", "none"),
                            ("--model", "sonnet"), ("--effort", "high"), ("--output-format", "json")):
            self.assertEqual(args[args.index(flag) + 1], value)
        self.assertEqual(call["process"].communicate_input, _sample_case().prompt)
        self.assertNotIn(_sample_case().expected, " ".join(args))
        self.assertEqual(call["env"]["ORCHESTRA_TASK"], "1")
        # Claude Code would prefer this variable to the effort under test.
        self.assertNotIn("CLAUDE_CODE_EFFORT_LEVEL", call["env"])
        self.assertFalse(Path(call["cwd"]).exists())

    def test_the_input_includes_the_cached_part_and_the_list_price_is_no_cost(self):
        response, _ = self.answer(result=" ok ", usage=self.USAGE, total_cost_usd=0.0157178)
        self.assertEqual((response.text, response.error), ("ok", None))
        self.assertEqual((response.input_tokens, response.output_tokens, response.total_tokens), (2556, 17, 2573))
        self.assertTrue(response.tokens_verified)
        self.assertIsNone(response.cost_usd)

    def test_an_incomplete_usage_stays_unknown(self):
        for usage in (None, {}, {**self.USAGE, "output_tokens": -1}, {**self.USAGE, "cache_read_input_tokens": "649"},
                      dict.fromkeys(self.USAGE, 0)):
            with self.subTest(usage=usage):
                response, _ = self.answer(result="ok", usage=usage)
                self.assertIsNone(response.error)
                self.assertEqual((response.input_tokens, response.output_tokens, response.total_tokens), (None,) * 3)
                self.assertFalse(response.tokens_verified)

    def test_every_error_has_a_fixed_text(self):
        for process, error in (
            ({"returncode": 1, "result": "secret"}, "claude exited with code 1"),
            ({"is_error": True, "result": "secret"}, "claude reported an error"),
            ({"stdout": "secret"}, "claude returned invalid JSON"),
            ({"stdout": "[]"}, "claude returned invalid JSON"),
            ({"result": " "}, "claude produced empty output"),
            ({"result": None}, "claude produced empty output"),
        ):
            with self.subTest(process=process):
                response, _ = self.answer(**process)
                self.assertEqual((response.error, response.text), (error, ""))
                self.assertEqual(_sanitize_error(error), error)


class ProcessLifecycleTests(unittest.TestCase):
    @unittest.skipIf(tests.WINDOWS, "Windows has no process groups")
    def test_timeout_sends_term_then_kill_and_reaps(self):
        proc = _FakeProcess(
            pid=9001,
            returncode=None,
            communicate_error=subprocess.TimeoutExpired(["fake"], 2.0),
            wait_errors=[subprocess.TimeoutExpired(["fake"], 0.5)],
        )
        signals: list[tuple[int, signal.Signals]] = []

        def fake_killpg(pid: int, sig: signal.Signals) -> None:
            signals.append((pid, sig))

        adapter = bp.ProviderBenchmarkAdapter(
            timeout_seconds=2.0,
            terminate_grace_seconds=0.5,
            catalog_loader=_sample_catalog,
            executable_resolver=lambda _: "/fake/agy",
            popen_factory=lambda *a, **kw: proc,
            clock=_FakeClock([100.0, 100.0, 102.1]),
        )
        with patch("os.killpg", side_effect=fake_killpg):
            resp = adapter.run_case(
                "execution",
                CandidateSpec("antigravity", "gemini-4-neon-high"),
                _sample_case(),
            )

        self.assertEqual(resp.text, "")
        self.assertEqual(resp.error, "antigravity timed out")
        self.assertEqual(resp.latency_ms, 2100)
        self.assertEqual(signals, [(9001, signal.SIGTERM), (9001, signal.SIGKILL)])
        self.assertEqual(len(proc.wait_calls), 2)
        self.assertTrue(proc.stdin.closed and proc.stdout.closed and proc.stderr.closed)

    @unittest.skipIf(tests.WINDOWS, "Windows has no process groups")
    def test_keyboard_interrupt_sends_term_then_kill_reaps_and_reraises(self):
        proc = _FakeProcess(
            pid=9002,
            returncode=None,
            communicate_error=KeyboardInterrupt(),
            wait_errors=[subprocess.TimeoutExpired(["fake"], 0.5)],
        )
        signals: list[tuple[int, signal.Signals]] = []

        def fake_killpg(pid: int, sig: signal.Signals) -> None:
            signals.append((pid, sig))

        adapter = bp.ProviderBenchmarkAdapter(
            catalog_loader=_sample_catalog,
            executable_resolver=lambda _: "/fake/opencode",
            popen_factory=lambda *a, **kw: proc,
        )
        with patch("os.killpg", side_effect=fake_killpg):
            with self.assertRaises(KeyboardInterrupt):
                adapter.run_case(
                    "execution",
                    CandidateSpec("opencode", "opencode/big-pickle"),
                    _sample_case(),
                )

        self.assertEqual(signals, [(9002, signal.SIGTERM), (9002, signal.SIGKILL)])
        self.assertEqual(len(proc.wait_calls), 2)
        self.assertTrue(proc.stdin.closed and proc.stdout.closed and proc.stderr.closed)

    def test_oserror_on_spawn_returns_sanitized_error(self):
        def broken_popen(*args, **kwargs):
            raise OSError("SECRET_PATH_DETAIL")

        adapter = bp.ProviderBenchmarkAdapter(
            catalog_loader=_sample_catalog,
            executable_resolver=lambda _: "/fake/codex",
            popen_factory=broken_popen,
            clock=_FakeClock([5.0, 5.05]),
        )
        resp = adapter.run_case(
            "execution",
            CandidateSpec("codex", "gpt-5-codex", "low"),
            _sample_case(),
        )
        self.assertEqual(resp.text, "")
        self.assertEqual(resp.error, "codex failed to start")
        self.assertEqual(resp.latency_ms, 50)
        self.assertNotIn("SECRET_PATH_DETAIL", resp.error or "")

    @unittest.skipIf(tests.WINDOWS, "Windows has no process groups")
    def test_leader_already_exited_still_signals_group_grace_and_kills(self):
        # Sub-case 1: leader already exited, child stays alive past grace -> SIGKILL sent.
        proc = _FakeProcess(pid=9003, returncode=0)
        signals: list[tuple[int, int | signal.Signals]] = []
        sleeps: list[float] = []
        clock = _FakeClock([10.0, 10.0, 10.05, 10.1])

        def fake_killpg(pid: int, sig: int | signal.Signals) -> None:
            signals.append((pid, sig))

        with patch("os.name", "posix"), \
                patch("os.killpg", side_effect=fake_killpg), \
                patch("benchmark.orchestra_benchmark_providers.time.monotonic", side_effect=clock), \
                patch("benchmark.orchestra_benchmark_providers.time.sleep", side_effect=sleeps.append):
            bp._terminate_and_reap(proc, 0.1)

        self.assertEqual(signals[0], (9003, signal.SIGTERM))
        self.assertIn((9003, 0), signals)
        self.assertEqual(signals[-1], (9003, signal.SIGKILL))
        self.assertEqual(len(proc.wait_calls), 1)
        self.assertTrue(sleeps and all(0.0 < s <= 0.05 for s in sleeps))

        # Sub-case 2: group exits during grace -> no SIGKILL.
        proc_ok = _FakeProcess(pid=9005, returncode=0)
        signals_ok: list[tuple[int, int | signal.Signals]] = []
        probes = 0
        clock_ok = _FakeClock([20.0, 20.0, 20.02])

        def fake_killpg_ok(pid: int, sig: int | signal.Signals) -> None:
            nonlocal probes
            signals_ok.append((pid, sig))
            if sig == 0:
                probes += 1
                if probes >= 2:
                    raise ProcessLookupError

        with patch("os.name", "posix"), \
                patch("os.killpg", side_effect=fake_killpg_ok), \
                patch("benchmark.orchestra_benchmark_providers.time.monotonic", side_effect=clock_ok), \
                patch("benchmark.orchestra_benchmark_providers.time.sleep"):
            bp._terminate_and_reap(proc_ok, 0.1)

        self.assertEqual(signals_ok, [(9005, signal.SIGTERM), (9005, 0), (9005, 0)])
        self.assertEqual(len(proc_ok.wait_calls), 1)

        # Sub-case 3: group already gone on SIGTERM -> no SIGKILL, still reaps.
        proc_gone = _FakeProcess(pid=9006, returncode=0)
        signals_gone: list[tuple[int, int | signal.Signals]] = []

        def fake_killpg_gone(pid: int, sig: int | signal.Signals) -> None:
            signals_gone.append((pid, sig))
            raise ProcessLookupError

        with patch("os.name", "posix"), patch("os.killpg", side_effect=fake_killpg_gone):
            bp._terminate_and_reap(proc_gone, 0.1)

        self.assertEqual(signals_gone, [(9006, signal.SIGTERM)])
        self.assertEqual(len(proc_gone.wait_calls), 1)

    @unittest.skipIf(tests.WINDOWS, "Windows has no process groups")
    def test_leader_exits_immediately_on_term_still_kills_surviving_group(self):
        proc = _FakeProcess(pid=9004, returncode=None)
        signals: list[tuple[int, int | signal.Signals]] = []
        sleeps: list[float] = []
        clock = _FakeClock([50.0, 50.0, 50.05, 50.1])

        def fake_killpg(pid: int, sig: int | signal.Signals) -> None:
            signals.append((pid, sig))
            if sig == signal.SIGTERM:
                proc.returncode = -15

        with patch("os.name", "posix"), \
                patch("os.killpg", side_effect=fake_killpg), \
                patch("benchmark.orchestra_benchmark_providers.time.monotonic", side_effect=clock), \
                patch("benchmark.orchestra_benchmark_providers.time.sleep", side_effect=sleeps.append):
            bp._terminate_and_reap(proc, 0.1)

        self.assertEqual(proc.returncode, -15)
        self.assertEqual(signals[0], (9004, signal.SIGTERM))
        self.assertIn((9004, 0), signals)
        self.assertEqual(signals[-1], (9004, signal.SIGKILL))
        self.assertEqual(len(proc.wait_calls), 1)
        self.assertTrue(sleeps and all(0.0 < s <= 0.05 for s in sleeps))

    def test_windows_stops_a_running_tool_with_its_programs(self):
        for returncode, stops in ((0, 0), (None, 1)):
            process = Mock(**{"poll.return_value": returncode})
            with self.subTest(returncode=returncode), patch("os.name", "nt"):
                bp._terminate_and_reap(process, 0.1)
            self.assertEqual(process.stop.call_count, stops)


class ProviderNormalizationIntegrationTests(unittest.TestCase):
    def test_antigravity_and_opencode_unknown_total_stay_none_and_excluded_from_token_set(self):
        case = _sample_case()
        agy_payload = json.dumps(
            {
                "status": "SUCCESS",
                "response": "agy-answer",
                "usage": {"input_tokens": 80, "output_tokens": 20, "thinking_tokens": 15},
            }
        )
        opencode_stdout = "\n".join(
            [
                json.dumps({"type": "text", "part": {"text": "opencode-answer"}}),
                json.dumps(
                    {
                        "type": "step_finish",
                        "part": {
                            "tokens": {"input": 80, "output": 20, "reasoning": 10},
                        },
                    }
                ),
            ]
        )

        def run_provider(spec: CandidateSpec, stdout: str) -> RawTrialResponse:
            adapter = bp.ProviderBenchmarkAdapter(
                catalog_loader=_sample_catalog,
                executable_resolver=lambda p: f"/fake/{p}",
                popen_factory=lambda *a, **kw: _FakeProcess(stdout=stdout),
            )
            return adapter.run_case("execution", spec, case)

        agy_spec = CandidateSpec("antigravity", "gemini-4-neon-high")
        opencode_spec = CandidateSpec("opencode", "opencode/big-pickle")

        agy_resp = run_provider(agy_spec, agy_payload)
        opencode_resp = run_provider(opencode_spec, opencode_stdout)

        for resp in (agy_resp, opencode_resp):
            self.assertEqual(resp.input_tokens, 80)
            self.assertEqual(resp.output_tokens, 20)
            self.assertIsNone(resp.total_tokens)
            self.assertFalse(resp.tokens_verified)

            normalized = normalize_trial_metric(
                TrialMetric(
                    case_id="c1",
                    passed=True,
                    input_tokens=resp.input_tokens,
                    output_tokens=resp.output_tokens,
                    total_tokens=resp.total_tokens,
                    tokens_verified=resp.tokens_verified,
                )
            )
            self.assertEqual(normalized.input_tokens, 80)
            self.assertEqual(normalized.output_tokens, 20)
            self.assertIsNone(normalized.total_tokens)
            self.assertIsNone(normalized.effective_total_tokens)

        case_ids = list_case_ids("execution")

        def build_from_resp(spec: CandidateSpec, resp: RawTrialResponse):
            return build_candidate_result(
                "execution",
                spec,
                [
                    TrialMetric(
                        case_id=cid,
                        passed=True,
                        input_tokens=resp.input_tokens,
                        output_tokens=resp.output_tokens,
                        total_tokens=resp.total_tokens,
                        tokens_verified=resp.tokens_verified,
                    )
                    for cid in case_ids
                ],
            )

        agy_result = build_from_resp(agy_spec, agy_resp)
        opencode_result = build_from_resp(opencode_spec, opencode_resp)
        self.assertIsNone(agy_result.known_total_tokens)
        self.assertIsNone(opencode_result.known_total_tokens)

        opt = optimize_profiles([agy_result, opencode_result])
        self.assertIn("execution", opt.profiles["quality"])
        self.assertNotIn("execution", opt.profiles["token_savings"])
        self.assertIn("execution", opt.omitted_roles["token_savings"])


if __name__ == "__main__":
    unittest.main()
