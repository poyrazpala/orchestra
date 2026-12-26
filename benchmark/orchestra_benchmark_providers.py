"""Isolated, read-only provider adapter for Orchestra Stage 1B benchmarks."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time
from typing import Any

from core import providers, system
from benchmark.hard.sandbox import SANDBOX_EXEC
from benchmark.orchestra_benchmark import (
    BenchmarkValidationError,
    CandidateSpec,
    ProviderLimitError,
    RawTrialResponse,
    validate_candidate,
)
from benchmark.orchestra_benchmark_cases import BenchmarkCase


DEFAULT_TIMEOUT_SECONDS = 60.0
TERMINATE_GRACE_SECONDS = 0.5

OPENCODE_DENY_CONFIG: dict[str, Any] = {
    "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
    "policies": [{"action": "tool.use", "resource": "*", "effect": "deny"}],
}

# Headless agy cannot ask for a permission, so an open request ends the turn with an empty answer.
# A refusal goes back to the model, which then answers without tools, as the fixtures intend.
AGY_DENY_SETTINGS: dict[str, Any] = {
    "permissions": {"allow": [], "ask": [], "deny": ["command(*)", "read_file(*)"]},
}

# Codex has no setting for "no tools". With a shell a model could run the code that it is asked to write. Newer models
# still see a tool named `exec`, but without its host it runs nothing.
CODEX_NO_TOOLS = (
    *(arg for feature in ("shell_tool", "unified_exec", "code_mode_host", "apps", "plugins", "image_generation",
                          "browser_use", "computer_use", "multi_agent", "multi_agent_v2")
      for arg in ("--disable", feature)),
    "-c", 'web_search="disabled"',
    # Some models try to start a subagent although the features for it are off.
    "--no-subagents",
)

_LIMIT_RE = re.compile(r"usage limit|rate.?limit|quota|resource.?exhausted|\b429\b", re.IGNORECASE)

_SAFE_STATUS_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")


@dataclass(frozen=True, slots=True)
class _ProcessOutcome:
    returncode: int | None
    stdout: str
    stderr: str
    latency_ms: int
    timed_out: bool = False
    start_error: str | None = None


def _validate_timeout(value: float, label: str = "timeout_seconds") -> float:
    if type(value) not in (int, float):
        raise BenchmarkValidationError(f"{label} must be a positive finite number.")
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        raise BenchmarkValidationError(f"{label} must be a positive finite number.")
    return number


def _opt_non_neg_int(value: Any) -> int | None:
    if type(value) is int and value >= 0:
        return value
    return None


def _opt_positive_int(value: Any) -> int | None:
    if type(value) is int and value > 0:
        return value
    return None


def _opt_positive_float(value: Any) -> float | None:
    if type(value) not in (int, float):
        return None
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        return None
    return number


def _safe_status_token(status: Any) -> str:
    if not isinstance(status, str):
        return "invalid"
    cleaned = "".join(ch for ch in status[:32] if ch in _SAFE_STATUS_CHARS)
    return cleaned or "invalid"


def _elapsed_ms(start: float, clock: Callable[[], float]) -> int:
    return max(0, int(round((clock() - start) * 1000.0)))


def _error_response(message: str, latency_ms: int) -> RawTrialResponse:
    return RawTrialResponse(text="", latency_ms=latency_ms, error=message)


def _instruction_files(provider: str) -> list[Path]:
    """The user's global instructions. They are meant for chats and would change the answers."""
    if provider == "codex":
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        return [home / "AGENTS.override.md", home / "AGENTS.md"]
    folders = (Path.home() / ".gemini", Path.home() / ".gemini" / "config")
    return [folder / name for folder in folders for name in ("GEMINI.md", "AGENTS.md", "rules")]


def _without_instructions(provider: str, args: list[str]) -> list[str]:
    """Keep the tool from reading them. It has no setting for that, but goes on without a file that it cannot read."""
    if not os.path.exists(SANDBOX_EXEC):  # Only macOS has it.
        return args
    # The sandbox compares the real path, also when the file is a link.
    paths = [json.dumps(str(path.resolve()), ensure_ascii=False) for path in _instruction_files(provider)]
    hidden = " ".join(f"(subpath {path})" for path in paths)
    return [SANDBOX_EXEC, "-p", f"(version 1)(allow default)(deny file-read-data {hidden})", *args]


def _check_limit(provider: str, outcome: _ProcessOutcome, response: RawTrialResponse) -> RawTrialResponse:
    """Return the response unless the call failed because of the user's quota."""
    if response.error is not None and _LIMIT_RE.search(outcome.stdout + outcome.stderr):
        raise ProviderLimitError(f"{provider} reached its usage limit.")
    return response


def validate_candidate_in_catalog(
    candidate: CandidateSpec,
    options: Sequence[Mapping[str, Any]],
) -> None:
    """Verify exact model and effort match against a provider catalog snapshot."""
    if not isinstance(options, Sequence) or isinstance(options, (str, bytes)):
        raise BenchmarkValidationError(
            f"{candidate.provider} catalog must be a sequence of model entries."
        )
    exact_matches = [
        entry
        for entry in options
        if isinstance(entry, Mapping) and entry.get("model") == candidate.model
    ]
    if not exact_matches:
        raise BenchmarkValidationError(
            f"Model {candidate.model!r} is not listed in {candidate.provider} catalog."
        )
    if len(exact_matches) > 1:
        raise BenchmarkValidationError(
            f"Model {candidate.model!r} is ambiguous in {candidate.provider} catalog."
        )
    if candidate.effort is not None:
        if candidate.provider == "opencode":
            raise BenchmarkValidationError("OpenCode does not support effort.")
        efforts = exact_matches[0].get("efforts")
        if not isinstance(efforts, (list, tuple)) or candidate.effort not in efforts:
            raise BenchmarkValidationError(
                f"Effort {candidate.effort!r} is not supported by "
                f"{candidate.provider} model {candidate.model!r}."
            )


def _signal_process_group(process: Any, sig: signal.Signals) -> bool:
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        return False
    except PermissionError:
        if sig == signal.SIGTERM:
            process.terminate()
        else:
            process.kill()
    return True


def _process_group_exists(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _reap_process(process: Any, grace_seconds: float) -> None:
    try:
        process.wait(timeout=grace_seconds)
    except subprocess.TimeoutExpired:
        process.wait()


def _wait_for_group_exit(pgid: int, deadline: float) -> bool:
    while True:
        if not _process_group_exists(pgid):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0.0:
            return False
        time.sleep(min(0.05, remaining))


def _close_pipes(process: Any) -> None:
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(process, name, None)
        if stream is None:
            continue
        try:
            stream.close()
        except (OSError, ValueError):
            pass


def _terminate_and_reap(process: Any, grace_seconds: float) -> None:
    if os.name != "posix":
        if process.poll() is None:
            process.stop()
        return

    pgid = process.pid
    deadline = time.monotonic() + grace_seconds
    if not _signal_process_group(process, signal.SIGTERM):
        _reap_process(process, grace_seconds)
        return

    remaining = max(0.0, deadline - time.monotonic())
    try:
        process.wait(timeout=remaining)
    except subprocess.TimeoutExpired:
        _signal_process_group(process, signal.SIGKILL)
        _reap_process(process, grace_seconds)
        return

    if not _wait_for_group_exit(pgid, deadline):
        _signal_process_group(process, signal.SIGKILL)


def _run_subprocess(
    args: list[str],
    *,
    cwd: Path,
    prompt: str | None,
    env: Mapping[str, str] | None,
    timeout_seconds: float,
    grace_seconds: float,
    popen_factory: Callable[..., Any],
    clock: Callable[[], float],
) -> _ProcessOutcome:
    start = clock()
    deadline = start + timeout_seconds
    stdin_mode = subprocess.PIPE if prompt is not None else subprocess.DEVNULL
    try:
        process = popen_factory(
            args,
            cwd=cwd,
            env=dict(env) if env is not None else None,
            stdin=stdin_mode,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
    except OSError:
        return _ProcessOutcome(
            returncode=None,
            stdout="",
            stderr="",
            latency_ms=_elapsed_ms(start, clock),
            start_error="failed to start process",
        )

    try:
        remaining = max(0.0, deadline - clock())
        stdout, stderr = process.communicate(input=prompt, timeout=remaining)
    except subprocess.TimeoutExpired:
        _terminate_and_reap(process, grace_seconds)
        return _ProcessOutcome(
            returncode=process.returncode,
            stdout="",
            stderr="",
            latency_ms=_elapsed_ms(start, clock),
            timed_out=True,
        )
    except KeyboardInterrupt:
        _terminate_and_reap(process, grace_seconds)
        raise
    except BaseException:
        _terminate_and_reap(process, grace_seconds)
        raise
    finally:
        _close_pipes(process)

    return _ProcessOutcome(
        returncode=process.returncode,
        stdout=stdout if isinstance(stdout, str) else "",
        stderr=stderr if isinstance(stderr, str) else "",
        latency_ms=_elapsed_ms(start, clock),
    )


def _extract_codex_usage(events_stdout: str) -> tuple[int | None, int | None, int | None, bool, bool]:
    usage: dict[str, Any] | None = None
    saw_failed = False
    for raw in events_stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        event_type = event.get("type")
        if event_type == "turn.failed":
            saw_failed = True
        elif event_type == "turn.completed" and isinstance(event.get("usage"), dict):
            usage = event["usage"]

    if usage is None:
        return None, None, None, False, saw_failed

    input_tokens = _opt_non_neg_int(usage.get("input_tokens"))
    output_tokens = _opt_non_neg_int(usage.get("output_tokens"))
    total_tokens = _opt_non_neg_int(usage.get("total_tokens"))

    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens
    if (
        total_tokens is not None
        and input_tokens is not None
        and output_tokens is not None
        and total_tokens < input_tokens + output_tokens
    ):
        total_tokens = None

    if total_tokens == 0:
        total_tokens = None
        if input_tokens == 0:
            input_tokens = None
        if output_tokens == 0:
            output_tokens = None

    tokens_verified = total_tokens is not None and total_tokens > 0
    return input_tokens, output_tokens, total_tokens, tokens_verified, saw_failed


def _parse_codex_response(outcome: _ProcessOutcome, last_message_path: Path) -> RawTrialResponse:
    if outcome.start_error:
        return _error_response("codex failed to start", outcome.latency_ms)
    if outcome.timed_out:
        return _error_response("codex timed out", outcome.latency_ms)
    if outcome.returncode != 0:
        return _error_response(f"codex exited with code {outcome.returncode}", outcome.latency_ms)

    input_tokens, output_tokens, total_tokens, tokens_verified, saw_failed = _extract_codex_usage(
        outcome.stdout
    )
    if saw_failed:
        return _error_response("codex reported turn failure", outcome.latency_ms)

    try:
        text = last_message_path.read_text(encoding="utf-8").strip()
    except OSError:
        return _error_response("codex output message missing", outcome.latency_ms)
    if not text:
        return _error_response("codex produced empty output", outcome.latency_ms)

    return RawTrialResponse(
        text=text,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cost_usd=None,
        latency_ms=outcome.latency_ms,
        tokens_verified=tokens_verified,
        cost_verified=False,
        error=None,
    )


def _parse_antigravity_response(outcome: _ProcessOutcome) -> RawTrialResponse:
    if outcome.start_error:
        return _error_response("antigravity failed to start", outcome.latency_ms)
    if outcome.timed_out:
        return _error_response("antigravity timed out", outcome.latency_ms)

    try:
        payload = json.loads(outcome.stdout)
    except ValueError:
        if outcome.returncode != 0:
            return _error_response(
                f"antigravity exited with code {outcome.returncode}",
                outcome.latency_ms,
            )
        return _error_response("antigravity returned invalid JSON", outcome.latency_ms)

    if not isinstance(payload, dict):
        return _error_response("antigravity returned invalid JSON", outcome.latency_ms)

    status = payload.get("status")
    if outcome.returncode != 0 or status != "SUCCESS":
        status_token = _safe_status_token(status)
        return _error_response(
            f"antigravity failed (exit={outcome.returncode}, status={status_token})",
            outcome.latency_ms,
        )

    response = payload.get("response")
    if not isinstance(response, str) or not response.strip():
        return _error_response("antigravity produced empty output", outcome.latency_ms)

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    tokens_verified = False

    usage = payload.get("usage")
    if isinstance(usage, dict):
        input_tokens = _opt_non_neg_int(usage.get("input_tokens"))
        output_tokens = _opt_non_neg_int(usage.get("output_tokens"))
        thinking_tokens = _opt_non_neg_int(usage.get("thinking_tokens"))
        reasoning_tokens = _opt_non_neg_int(usage.get("reasoning_tokens"))
        explicit_total = _opt_positive_int(usage.get("total_tokens"))

        if explicit_total is not None:
            if (
                input_tokens is not None
                and output_tokens is not None
                and explicit_total < input_tokens + output_tokens
            ):
                total_tokens = None
            else:
                total_tokens = explicit_total
                tokens_verified = True
        else:
            # Do not guess totals when thinking/reasoning overlap or total is omitted.
            _ = (thinking_tokens, reasoning_tokens)
            total_tokens = None
            tokens_verified = False

        if input_tokens == 0 and output_tokens == 0 and total_tokens is None:
            input_tokens = None
            output_tokens = None

    return RawTrialResponse(
        text=response.strip(),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cost_usd=None,
        latency_ms=outcome.latency_ms,
        tokens_verified=tokens_verified,
        cost_verified=False,
        error=None,
    )


def _parse_claude_response(outcome: _ProcessOutcome) -> RawTrialResponse:
    if outcome.start_error:
        return _error_response("claude failed to start", outcome.latency_ms)
    if outcome.timed_out:
        return _error_response("claude timed out", outcome.latency_ms)
    if outcome.returncode != 0:
        return _error_response(f"claude exited with code {outcome.returncode}", outcome.latency_ms)

    try:
        payload = json.loads(outcome.stdout)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return _error_response("claude returned invalid JSON", outcome.latency_ms)
    if payload.get("is_error"):
        return _error_response("claude reported an error", outcome.latency_ms)
    text = payload.get("result")
    if not isinstance(text, str) or not text.strip():
        return _error_response("claude produced empty output", outcome.latency_ms)

    # Claude counts the cached part of the input separately. The other tools include it.
    usage = payload.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    parts = [
        _opt_non_neg_int(usage.get(name))
        for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    ]
    input_tokens = sum(parts) if None not in parts else None
    output_tokens = _opt_non_neg_int(usage.get("output_tokens"))
    known = bool(input_tokens) and output_tokens is not None

    return RawTrialResponse(
        text=text.strip(),
        input_tokens=input_tokens if known else None,
        output_tokens=output_tokens if known else None,
        total_tokens=input_tokens + output_tokens if known else None,
        # The cost that Claude Code names is the list price, which a plan does not charge.
        cost_usd=None,
        latency_ms=outcome.latency_ms,
        tokens_verified=known,
        cost_verified=False,
        error=None,
    )


def _extract_opencode_verified_cost_usd(part: Mapping[str, Any]) -> float | None:
    if "cost_usd" in part:
        return _opt_positive_float(part.get("cost_usd"))
    currency = part.get("currency")
    if currency is None:
        currency = part.get("cost_currency")
    if isinstance(currency, str) and currency.strip().casefold() == "usd":
        return _opt_positive_float(part.get("cost"))
    return None


def _extract_opencode_step_tokens(
    tokens: Any,
) -> tuple[int | None, int | None, int | None]:
    if not isinstance(tokens, dict):
        return None, None, None

    inp = _opt_non_neg_int(tokens.get("input"))
    out = _opt_non_neg_int(tokens.get("output"))
    tot = _opt_non_neg_int(tokens.get("total"))
    reasoning = _opt_non_neg_int(tokens.get("reasoning"))
    cache = tokens.get("cache")
    has_nonzero_cache = isinstance(cache, dict) and any(
        isinstance(cache.get(k), int) and type(cache.get(k)) is int and cache[k] > 0
        for k in ("read", "write")
    )

    if tot is None and inp is not None and out is not None:
        if (reasoning is not None and reasoning > 0) or has_nonzero_cache:
            tot = None
        else:
            tot = inp + out

    if tot is not None and inp is not None and out is not None and tot < inp + out:
        tot = None

    if tot == 0:
        tot = None
        if inp == 0:
            inp = None
        if out == 0:
            out = None
    elif tot is None and inp == 0 and out == 0:
        inp = None
        out = None

    return inp, out, tot


def _parse_opencode_response(outcome: _ProcessOutcome) -> RawTrialResponse:
    if outcome.start_error:
        return _error_response("opencode failed to start", outcome.latency_ms)
    if outcome.timed_out:
        return _error_response("opencode timed out", outcome.latency_ms)
    if outcome.returncode != 0:
        return _error_response(f"opencode exited with code {outcome.returncode}", outcome.latency_ms)

    text_parts: list[str] = []
    saw_json = False
    saw_error = False
    step_tokens: list[tuple[int | None, int | None, int | None]] = []
    step_costs: list[float | None] = []

    for raw in outcome.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        saw_json = True
        event_type = event.get("type")
        if event_type == "text":
            part = event.get("part")
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                text_parts.append(part["text"])
        elif event_type == "step_finish":
            part = event.get("part")
            if isinstance(part, dict):
                step_tokens.append(_extract_opencode_step_tokens(part.get("tokens")))
                step_costs.append(_extract_opencode_verified_cost_usd(part))
            else:
                step_tokens.append((None, None, None))
                step_costs.append(None)
        elif event_type == "error":
            saw_error = True

    if saw_error:
        return _error_response("opencode reported an error", outcome.latency_ms)

    text = "".join(text_parts).strip()
    if not text:
        if not saw_json and outcome.stdout.strip():
            return _error_response("opencode returned invalid JSON", outcome.latency_ms)
        return _error_response("opencode produced empty output", outcome.latency_ms)

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    tokens_verified = False
    cost_usd: float | None = None
    cost_verified = False

    if step_tokens:
        inputs = [entry[0] for entry in step_tokens]
        outputs = [entry[1] for entry in step_tokens]
        totals = [entry[2] for entry in step_tokens]
        if all(v is not None for v in inputs):
            summed_in = sum(v for v in inputs if v is not None)
            input_tokens = summed_in if summed_in > 0 else None
        if all(v is not None for v in outputs):
            summed_out = sum(v for v in outputs if v is not None)
            output_tokens = summed_out if summed_out > 0 else None
        if all(v is not None for v in totals):
            summed_total = sum(v for v in totals if v is not None)
            if summed_total > 0:
                total_tokens = summed_total
                tokens_verified = True

    if step_costs and all(v is not None for v in step_costs):
        summed_cost = round(sum(v for v in step_costs if v is not None), 10)
        if summed_cost > 0.0:
            cost_usd = summed_cost
            cost_verified = True

    return RawTrialResponse(
        text=text,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cost_usd=cost_usd,
        latency_ms=outcome.latency_ms,
        tokens_verified=tokens_verified,
        cost_verified=cost_verified,
        error=None,
    )


class ProviderBenchmarkAdapter:
    """Execute synthetic benchmark prompts through read-only provider CLIs."""

    def __init__(
        self,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        catalog_loader: Callable[[str], Sequence[Mapping[str, Any]]] | None = None,
        executable_resolver: Callable[[str], str] | None = None,
        popen_factory: Callable[..., Any] = system.Program,
        clock: Callable[[], float] = time.monotonic,
        terminate_grace_seconds: float = TERMINATE_GRACE_SECONDS,
    ) -> None:
        self.timeout_seconds = _validate_timeout(timeout_seconds)
        self._catalog_loader = catalog_loader
        self._executable_resolver = executable_resolver
        self._popen_factory = popen_factory
        self._clock = clock
        self._terminate_grace_seconds = _validate_timeout(
            terminate_grace_seconds, "terminate_grace_seconds"
        )
        self._catalog_cache: dict[str, tuple[Mapping[str, Any], ...]] = {}

    def _get_catalog(self, provider: str) -> tuple[Mapping[str, Any], ...]:
        cached = self._catalog_cache.get(provider)
        if cached is not None:
            return cached
        loader = self._catalog_loader if self._catalog_loader is not None else providers.model_options
        raw = loader(provider)
        if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
            raise BenchmarkValidationError(
                f"{provider} catalog must be a sequence of model entries."
            )
        snapshot = tuple(raw)
        self._catalog_cache[provider] = snapshot
        return snapshot

    def _resolve_executable(self, provider: str) -> str:
        resolver = (
            self._executable_resolver
            if self._executable_resolver is not None
            else providers._executable
        )
        return resolver(provider)

    def run_case(
        self,
        role: str,
        candidate: CandidateSpec,
        case: BenchmarkCase,
        *,
        timeout_seconds: float | None = None,
    ) -> RawTrialResponse:
        if not isinstance(case, BenchmarkCase) or not isinstance(case.prompt, str) or not case.prompt.strip():
            raise BenchmarkValidationError("case must be a BenchmarkCase with a non-empty prompt.")
        spec = validate_candidate(role, candidate)
        timeout = (
            self.timeout_seconds
            if timeout_seconds is None
            else _validate_timeout(timeout_seconds)
        )
        catalog = self._get_catalog(spec.provider)
        validate_candidate_in_catalog(spec, catalog)
        executable = self._resolve_executable(spec.provider)
        prompt = case.prompt

        with tempfile.TemporaryDirectory(prefix=f"orchestra-bench-{spec.provider}-") as tmp:
            temp_dir = Path(tmp)
            if spec.provider == "codex":
                last_message_path = temp_dir / "response.txt"
                args = [
                    executable,
                    "exec",
                    "-c", 'approval_policy="never"',
                    "--skip-git-repo-check",
                    "--ephemeral",
                    "--ignore-user-config",
                    "--ignore-rules",
                    *CODEX_NO_TOOLS,
                    "--model", spec.model,
                    "--sandbox", "read-only",
                    "--output-last-message", str(last_message_path),
                    "--json",
                ]
                if spec.effort is not None:
                    args.extend(["-c", f"model_reasoning_effort={json.dumps(spec.effort)}"])
                args.append("-")
                outcome = _run_subprocess(
                    _without_instructions("codex", args),
                    cwd=temp_dir,
                    prompt=prompt,
                    env=None,
                    timeout_seconds=timeout,
                    grace_seconds=self._terminate_grace_seconds,
                    popen_factory=self._popen_factory,
                    clock=self._clock,
                )
                return _check_limit("codex", outcome, _parse_codex_response(outcome, last_message_path))

            if spec.provider == "antigravity":
                args = [
                    executable,
                    # A shared server would answer with the instructions that it has read.
                    "--no-server",
                    "--model", spec.model,
                    "--mode", "plan",
                    "--sandbox",
                    "--settings", json.dumps(AGY_DENY_SETTINGS),
                    "--disable-slash-commands",
                    "--output-format", "json",
                    "--print-timeout", f"{max(1, math.ceil(timeout))}s",
                ]
                if spec.effort is not None:
                    args.extend(["--effort", spec.effort])
                args.extend(["-p", prompt])
                outcome = _run_subprocess(
                    _without_instructions("antigravity", args),
                    cwd=temp_dir,
                    prompt=None,
                    # The /model hook must not take a benchmark call for the user's own chat.
                    env={**os.environ, "ORCHESTRA_TASK": "1"},
                    timeout_seconds=timeout,
                    grace_seconds=self._terminate_grace_seconds,
                    popen_factory=self._popen_factory,
                    clock=self._clock,
                )
                return _check_limit("antigravity", outcome, _parse_antigravity_response(outcome))

            if spec.provider == "claude":
                args = [
                    executable,
                    "-p",
                    "--restricted",
                    "--strict-mcp-config",
                    "--no-session-persistence",
                    "--disable-slash-commands",
                    "--tools", "",
                    "--permission-mode", "dontAsk",
                    "--permission-prompts", "none",
                    "--model", spec.model,
                    "--output-format", "json",
                ]
                if spec.effort is not None:
                    args.extend(["--effort", spec.effort])
                env = {**os.environ, "ORCHESTRA_TASK": "1"}
                # This variable would win over --effort.
                env.pop("CLAUDE_CODE_EFFORT_LEVEL", None)
                outcome = _run_subprocess(
                    args,
                    cwd=temp_dir,
                    prompt=prompt,
                    env=env,
                    timeout_seconds=timeout,
                    grace_seconds=self._terminate_grace_seconds,
                    popen_factory=self._popen_factory,
                    clock=self._clock,
                )
                return _check_limit("claude", outcome, _parse_claude_response(outcome))

            env = os.environ.copy()
            env["OPENCODE_CONFIG_CONTENT"] = json.dumps(
                OPENCODE_DENY_CONFIG, separators=(",", ":")
            )
            args = [
                executable,
                "run",
                # The shared background server would do the work and ignore the deny rules.
                "--standalone",
                "--model", spec.model,
                "--format", "json",
                "--archived",
                "--",
                prompt,
            ]
            outcome = _run_subprocess(
                args,
                cwd=temp_dir,
                prompt=None,
                env=env,
                timeout_seconds=timeout,
                grace_seconds=self._terminate_grace_seconds,
                popen_factory=self._popen_factory,
                clock=self._clock,
            )
            return _check_limit("opencode", outcome, _parse_opencode_response(outcome))
