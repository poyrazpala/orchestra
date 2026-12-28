"""Run one task through its explicitly selected provider and model."""

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from itertools import islice
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid

from core import system


CATALOG_TIMEOUT = 30
TASK_TIMEOUT = 900
SESSION_TIMEOUT = 3600
LISTED_FILES = 200
GUIDE_CHARS = 20_000

# Git commands that throw away work for good. Codex, Antigravity and Claude Code keep an agent out of `.git`
# with their sandbox. OpenCode has none and would run them without a question. The rules read the text of a
# command, so they stop a careless agent, not one that hides the command in a script.
_LOSING_WORK = (
    "reset *--hard", "clean ", "checkout -- ", "checkout .", "restore ", "stash drop", "stash clear", "branch -D",
    "filter-branch", "push --force", "push * --force", "push -f", "push * -f", "push * +", "push --mirror",
    "push --delete", "push * --delete",
)

_running: set[system.Program] = set()
_cancelled = False
# Each tool prints the id in its first JSON line. Text from a model has escaped quotes and cannot match.
_SESSION_KEYS = {"codex": "thread_id", "agy": "conversation_id", "opencode": "sessionID", "claude": "session_id"}

# An alias stands for the newest version of a model. Claude Code takes full ids too, and lowers an effort that a
# model does not have.
CLAUDE_MODELS = ("fable", "opus", "sonnet", "haiku")
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
_CLAUDE_COMMAND_TIMEOUT = 30 * 60 * 1000
SERVER_EXIT_TIMEOUT = 10  # For the app server of Codex to save the thread after its input has ended.
SOUND_BYTES = 39_000_000  # OpenAI takes 50 MiB per sound in base64. A larger one stays in the thread and ends it.
# The files that Codex takes as audio, and other sound files that it cannot open.
_SOUNDS, _OTHER_SOUNDS = ("wav", "mp3", "m4a", "webm", "ogg"), ("aiff", "aif", "flac")
_SOUND_END = re.compile(rf"\.({'|'.join(_SOUNDS + _OTHER_SOUNDS)})(?![\w-]|\.\w)", re.I)
_NAME_STARTS = "\"'`’‘“”«»()[]{}<>=:,;*|"  # A file name in a message can start after one of these or a space.
_QUOTES = {'"': '"', "'": "'", "`": "`", "’": "‘’", "”": "“”", "»": "«"}  # The marks that open a closing one.


@dataclass
class Session:
    """A conversation at a provider. A task that gets one continues it, or opens it and fills in the id."""

    id: str | None = None
    tokens: dict | None = None  # What the last message used: new input, input from the cache, output.
    counted: dict | None = None  # Codex reports the sum of the whole session. This is its last one.
    seen: Callable[[dict], None] | None = None  # Gets every event while the tool is still working.

    def spend(self, **amounts) -> None:
        self.tokens = {name: amount + (self.tokens or {}).get(name, 0) for name, amount in amounts.items()}


def _executable(provider: str) -> str:
    commands = {
        "codex": "codex",
        "antigravity": "agy",
        "opencode": "opencode",
        "claude": "claude",
    }
    command = commands.get(provider)
    if not command:
        raise RuntimeError(f"Bilinmeyen sağlayıcı: {provider}")
    executable = shutil.which(command)
    file = command + system.EXE
    if not executable and provider in ("antigravity", "claude"):
        executable = shutil.which(str(Path.home() / ".local" / "bin" / file))
    if not executable and provider == "opencode":
        for candidate in (
            Path.home() / ".opencode" / "bin" / file,
            Path("/opt/homebrew/bin") / command,
            Path.home() / ".local" / "bin" / file,
        ):
            executable = shutil.which(str(candidate))
            if executable:
                break
    if not executable:
        raise RuntimeError(f"{command} komutu bulunamadı.")
    return str(Path(executable).absolute())


def cancelled() -> bool:
    return _cancelled


def cancel() -> None:
    """Stop every running tool and let no other one start, because the user has ended the run."""
    global _cancelled
    _cancelled = True
    for process in tuple(_running):
        process.stop()


def _follow(process: system.Program, prompt: str | None, seen: Callable[[dict], None], timeout: float,
            threads: list[tuple], output: list[str], errors: list[str]) -> None:
    """Like communicate(), but every event goes to `seen` as soon as the tool has printed it.

    What has arrived stays in `output` and `errors`, also when the wait ends with an exception.
    """
    def read(stream, lines, watch):
        for line in stream:
            lines.append(line)
            if watch:
                with suppress(Exception):  # Watching must never break the work.
                    for event in _json_events(line):
                        seen(event)

    def write():
        with suppress(OSError):  # The tool may end without having read it all.
            try:
                process.stdin.write(prompt)
            finally:
                process.stdin.close()

    jobs = [("stdout", read, (process.stdout, output, True)), ("stderr", read, (process.stderr, errors, False))]
    if prompt is not None:
        jobs.append(("stdin", write, ()))
    for name, target, args in jobs:
        threads.append((name, threading.Thread(target=target, args=args, daemon=True)))
        threads[-1][1].start()
    deadline = time.monotonic() + timeout

    def left():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(process.args, timeout)
        return min(0.5, remaining)  # Nothing can interrupt a long wait on Windows.

    for _, thread in threads:
        while thread.is_alive():
            thread.join(left())
    while process.poll() is None:
        with suppress(subprocess.TimeoutExpired):
            process.wait(left())


def _abandon(process: system.Program, threads: list[tuple]) -> None:
    """Take what is still in the pipes of a stopped tool."""
    for name, thread in threads:
        thread.join(1)
        if thread.is_alive():  # A program that got away holds the pipe, and closing it would wait for that one.
            setattr(process, name, None)


def _invoke(
    args: list[str],
    *,
    cwd: Path | None = None,
    prompt: str | None = None,
    timeout: float = TASK_TIMEOUT,
    env: dict[str, str] | None = None,
    session: Session | None = None,
    talk: Callable | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a tool to its end. `talk` holds a conversation with it instead, with the arguments of _follow()."""
    command = Path(args[0]).stem  # On Windows the name ends in .exe or .cmd.
    seen = session and session.seen
    stdout, threads, output, errors = "", [], [], []
    stopped = f"{command} başlatılmadı, çalışma iptal edildi."
    if _cancelled:
        raise RuntimeError(stopped)
    try:
        with system.Program(
            args,
            cwd=cwd,
            # The first one tells the /model hook and `orchestra` that this is not the user's own chat. Without the
            # second one Claude Code sends usage statistics after its answer, and the answer waits for that.
            env={**os.environ, **(env or {}), "ORCHESTRA_TASK": "1",
                 **({"DISABLE_TELEMETRY": "1"} if command == "claude" else {})},
            stdin=subprocess.DEVNULL if prompt is None and not talk else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
        ) as process:
            _running.add(process)
            try:
                if _cancelled:
                    raise RuntimeError(stopped)
                if talk or seen:
                    if talk:
                        talk(process, seen, timeout, threads, output, errors)
                    else:
                        _follow(process, prompt, seen, timeout, threads, output, errors)
                    stdout, stderr = "".join(output), "".join(errors)
                else:
                    stdout, stderr = process.communicate(prompt, timeout=timeout)
            except BaseException:
                process.stop()
                if talk or seen:
                    _abandon(process, threads)
                    stdout = "".join(output)
                else:
                    with suppress(subprocess.TimeoutExpired):
                        stdout, _ = process.communicate(timeout=1)
                raise
            finally:
                _running.discard(process)
                # Also after a timeout, so that the next message goes on where this one stopped.
                key = _SESSION_KEYS.get(command)
                if session and key and (found := re.search(rf'"{key}"\s*:\s*"([\w-]+)"', stdout)):
                    session.id = found[1]
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"{command} {timeout} saniye içinde yanıt vermedi.") from error
    except OSError as error:
        raise RuntimeError(f"{command} başlatılamadı: {error}") from error
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


class ProviderError(RuntimeError):
    """A failure that the tool reports itself. `own` is its text without anything that the agent has said."""

    def __init__(self, message: str, own: str) -> None:
        super().__init__(message)
        self.own = own


def _process_error(result: subprocess.CompletedProcess[str], detail: str = "", own: str | None = None) -> RuntimeError:
    command = Path(result.args[0]).stem
    details = detail or result.stderr.strip() or result.stdout.strip()
    return ProviderError(f"{command} çalıştırma hatası ({result.returncode}): {details[-1200:]}",
                         f"{detail if own is None else own}\n{result.stderr}")


def _json_events(output: str):
    """The JSON objects in a tool's output, one per line. Other lines are skipped."""
    for line in output.splitlines():
        with suppress(ValueError):
            event = json.loads(line)
            if isinstance(event, dict):
                yield event


def _codex_catalog() -> tuple[str, list[dict]]:
    home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    try:
        catalogue = json.loads((home / "models_cache.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        catalogue = {}

    models = _visible_codex_models(catalogue)
    if models:
        return "Codex yerel model kataloğu", models

    result = _invoke([_executable("codex"), "debug", "models", "--bundled"], timeout=CATALOG_TIMEOUT)
    if result.returncode:
        raise _process_error(result)
    try:
        models = _visible_codex_models(json.loads(result.stdout))
    except ValueError as error:
        raise RuntimeError("Codex model kataloğu okunamadı.") from error
    if not models:
        raise RuntimeError("Codex model kataloğunda görünür model yok.")
    return "Codex ile gelen modeller (hesap erişimi doğrulanmadı)", models


def _visible_codex_models(catalogue: object) -> list[dict]:
    if not isinstance(catalogue, dict) or not isinstance(catalogue.get("models"), list):
        return []
    rows = []
    for model in catalogue["models"]:
        if not isinstance(model, dict) or model.get("visibility") != "list":
            continue
        slug = model.get("slug")
        if not isinstance(slug, str) or not slug:
            continue
        levels = model.get("supported_reasoning_levels")
        efforts = []
        if isinstance(levels, list):
            efforts = [
                level["effort"] for level in levels
                if isinstance(level, dict) and isinstance(level.get("effort"), str)
            ]
        modalities = model.get("input_modalities")
        hears = isinstance(modalities, list) and "audio" in modalities
        rows.append({"model": slug, "efforts": efforts, **({"audio": True} if hears else {})})
    return rows


def _antigravity_models(executable: str, directory: Path) -> str:
    result = _invoke([executable, "models"], cwd=directory, timeout=CATALOG_TIMEOUT)
    if result.returncode:
        raise _process_error(result)
    models = result.stdout.strip()
    if not models:
        raise RuntimeError("Antigravity model kataloğu boş döndü.")
    return models


def _antigravity_pinned_effort(label: str) -> str | None:
    match = re.search(r"\((low|medium|high|xhigh|max)\)\s*$", label, re.IGNORECASE)
    return match[1].casefold() if match else None


def _antigravity_model_entries(catalogue: str) -> list[tuple[str, str]]:
    """Return (provider ID, display label) pairs from agy's text catalogue."""
    entries = []
    for raw in catalogue.splitlines():
        line = raw.strip()
        if not line or line.casefold().rstrip(":") in {"available models", "no models available"}:
            continue
        line = re.sub(r"^(?:[-*•]+\s*)", "", line)
        # Official agy output aligns a canonical ID and a display name in columns.
        columns = re.match(r"^(\S+)(?:\t+| {2,})(.+?)\s*$", line)
        if columns and re.fullmatch(r"[a-z0-9][a-z0-9._:/-]*", columns.group(1)):
            entries.append((columns.group(1), columns.group(2)))
            continue
        # Older output contains a display label, optionally followed by its slug.
        if _antigravity_pinned_effort(line):
            entries.append((line, line))
            continue
        legacy = re.fullmatch(r"(.+?)\s+\(([^()]*)\)", line)
        if legacy:
            display = legacy.group(1).strip()
            slug = legacy.group(2).strip()
            if re.fullmatch(r"[a-z0-9][a-z0-9._:/-]*", slug):
                entries.append((slug, display))
            else:
                entries.append((line, line))
        else:
            entries.append((line, line))
    return list(dict.fromkeys(entries))


def _resolve_antigravity_model(selector: str, effort: str | None, entries: list[tuple[str, str]]) -> tuple[str, str | None]:
    """Resolve a selector to (agy model ID, effort to pass to agy)."""

    exact = [(model_id, display) for model_id, display in entries if selector == model_id]
    if not exact:
        exact = [(model_id, display) for model_id, display in entries if selector == display]
    if len(exact) > 1:
        raise RuntimeError(f"Antigravity model seçimi belirsiz: {selector}")
    if exact:
        model_id, display = exact[0]
        pinned = _antigravity_pinned_effort(display)
        if effort and pinned:
            if effort.casefold() != pinned.casefold():
                raise RuntimeError(f"Antigravity model seçicisindeki effort ile görev effort değeri çelişiyor: {display}")
            return model_id, None
        return model_id, effort

    candidates = []
    for model_id, display in entries:
        pinned = _antigravity_pinned_effort(display)
        base = re.sub(r"\s*\([^()]*\)\s*$", "", display).strip() if pinned else display
        alias = base.split()[-1] if base.split() else base
        if selector.casefold() not in (base.casefold(), alias.casefold(), model_id.casefold()):
            continue
        if effort and pinned and pinned.casefold() == effort.casefold():
            candidates.append((model_id, display, True))
        elif not effort or not pinned:
            candidates.append((model_id, display, False))
    if len(candidates) == 1:
        model_id, _, absorbed = candidates[0]
        return model_id, None if absorbed else effort
    if candidates:
        choices = ", ".join(dict.fromkeys(display for _, display, _ in candidates))
        raise RuntimeError(f"Antigravity model seçimi belirsiz: {selector}. Seçenekler: {choices}")
    raise RuntimeError(f"Antigravity model kataloğunda bulunamadı: {selector}")


def _opencode_models(executable: str) -> str:
    result = _invoke([executable, "models"], timeout=CATALOG_TIMEOUT)
    if result.returncode:
        raise _process_error(result)
    models = result.stdout.strip()
    if not models:
        raise RuntimeError("OpenCode model kataloğu boş döndü.")
    return models


def _opencode_model_ids(catalogue: str) -> list[str]:
    entries = []
    for raw in catalogue.splitlines():
        line = raw.strip()
        if not line or line.casefold().rstrip(":") in {"available models", "no models available"}:
            continue
        line = re.sub(r"^(?:[-*•]+\s*)", "", line)
        model_id = line.split()[0] if line.split() else ""
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/#-]*", model_id) and "/" in model_id:
            entries.append(model_id)
    return list(dict.fromkeys(entries))


def claude_names() -> dict[str, str]:
    """What Claude Code calls each model today, such as {"opus": "Opus 5.6"}. Empty when it does not say.

    No command lists them, but the greeting of its SDK protocol does. It holds no prompt, so no model runs.
    """
    greeting = json.dumps({"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}})
    try:
        result = _invoke([_executable("claude"), "-p", "--restricted", "--strict-mcp-config", "--no-session-persistence",
                          "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"],
                         prompt=greeting + "\n", timeout=CATALOG_TIMEOUT)
    except RuntimeError:
        return {}
    answer = next((event for event in _json_events(result.stdout) if event.get("type") == "control_response"), {})
    try:
        return {str(row["value"]): row["displayName"] for row in answer["response"]["response"]["models"]
                if isinstance(row["displayName"], str)}
    except (KeyError, TypeError):
        return {}


def list_models(provider: str) -> str:
    if provider == "codex":
        title, models = _codex_catalog()
        lines = [title]
        for option in models:
            slug = option["model"]
            efforts = option["efforts"]
            lines.append(f"{slug} ({', '.join(efforts)})" if efforts else slug)
        return "\n".join(lines)
    if provider == "antigravity":
        with tempfile.TemporaryDirectory(prefix="orchestra-agy-models-") as temporary:
            return _antigravity_models(_executable(provider), Path(temporary))
    if provider == "opencode":
        return _opencode_models(_executable(provider))
    if provider == "claude":
        lines = ["Claude Code modelleri (her ad en yeni sürümü seçer, claude-... biçiminde tam kimlik de yazılabilir)"]
        for option in model_options(provider):
            version = f" = {option['name']}" if "name" in option else ""
            lines.append(f"{option['model']}{version} ({', '.join(option['efforts'])})")
        return "\n".join(lines)
    raise RuntimeError(f"Bilinmeyen sağlayıcı: {provider}")


def model_options(provider: str) -> list[dict]:
    if provider == "codex":
        return _codex_catalog()[1]
    if provider == "antigravity":
        catalogue = list_models(provider)
        legacy_ids = {
            match[1] for line in catalogue.splitlines()
            if (match := re.search(r"\s\(([a-z][a-z0-9._:/-]*)\)$", line.strip()))
        }
        models = [
            {"model": model_id, "efforts": ["low", "medium", "high", "xhigh", "max"]
             if model_id in legacy_ids and not _antigravity_pinned_effort(display) else []}
            for model_id, display in _antigravity_model_entries(catalogue)
        ]
        if not models:
            raise RuntimeError("Antigravity model kataloğunda model kimliği bulunamadı.")
        return models
    if provider == "opencode":
        models = [{"model": model_id, "efforts": []} for model_id in _opencode_model_ids(list_models(provider))]
        if not models:
            raise RuntimeError("OpenCode model kataloğunda model kimliği bulunamadı.")
        return models
    if provider == "claude":
        _executable(provider)
        names = claude_names()
        return [{"model": model, "efforts": list(CLAUDE_EFFORTS), **({"name": names[model]} if model in names else {})}
                for model in CLAUDE_MODELS]
    raise RuntimeError(f"Bilinmeyen sağlayıcı: {provider}")


def run_task(task: dict, workspace: Path, prompt: str, session: Session | None = None) -> str:
    provider = task["provider"]
    runners = {"codex": _run_codex, "antigravity": _run_antigravity, "opencode": _run_opencode,
               "claude": _run_claude}
    if provider not in runners:
        raise RuntimeError(f"Bilinmeyen sağlayıcı: {provider}")
    answer = runners[provider](task, workspace, prompt, session)
    # An answer cut inside an emoji holds half a character, which cannot be written to a file.
    return answer.encode("utf-8", "replace").decode("utf-8")


def _session_options(session: Session | None) -> dict:
    return {"session": session, "timeout": SESSION_TIMEOUT} if session else {}


def _amount(usage: object, name: str) -> int:
    value = usage.get(name) if isinstance(usage, dict) else None
    return value if type(value) is int and value > 0 else 0


def _count_codex(session: Session, events: str, resumed: bool) -> None:
    total = None
    for event in _json_events(events):
        if event.get("type") == "turn.completed" and isinstance(event.get("usage"), dict):
            cached = _amount(event["usage"], "cached_input_tokens")
            total = {"input": max(0, _amount(event["usage"], "input_tokens") - cached), "cached": cached,
                     "output": _amount(event["usage"], "output_tokens")}
    if total and (session.counted or not resumed):  # Without an earlier sum the share of this message is unknown.
        session.spend(**{name: max(0, amount - (session.counted or {}).get(name, 0)) for name, amount in total.items()})
    session.counted = total or session.counted


def _codex_error(events: str) -> str:
    detail = ""
    for event in _json_events(events):
        if event.get("type") in ("error", "turn.failed"):
            detail = _error_detail(event.get("error") or event) or detail
    return detail


def _used_ui(events: str) -> bool:
    for event in _json_events(events):
        item = event.get("item")
        if (event.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "mcp_tool_call"
                and item.get("server") == "cua_repl" and item.get("tool") == "js"
                and item.get("status") == "completed" and not item.get("error")):
            return True
    return False


def _sound_files(text: str, workspace: Path) -> tuple[list[str], list[str], list[str]]:
    """The sound files that a message names: those that Codex takes, those that do not exist, and other formats."""
    found, missing, other = [], [], []
    for line in text.splitlines():
        for end in _SOUND_END.finditer(line):
            starts = (start for start in range(end.start()) if not line[start].isspace()
                      and (not start or line[start - 1].isspace() or line[start - 1] in _NAME_STARTS))
            # The longest name that exists, so that one with spaces wins over its last word.
            path = next((path for start in starts
                         if os.path.isfile(path := os.path.join(workspace, os.path.expanduser(line[start:end.end()])))), None)
            if path:
                path = os.path.abspath(path)
                files = found if end[1].lower() in _SOUNDS else other
                if not any(os.path.samefile(path, known) for known in files):
                    files.append(path)
                continue
            before, after = line[:end.start()], line[end.end():end.end() + 1]
            quote = max((before.rfind(mark) for mark in _QUOTES.get(after, "")), default=-1)
            name = (before[quote + 1:] if quote >= 0 else re.split(rf"[\s{re.escape(_NAME_STARTS)}]", before)[-1]) + end[0]
            # A lone ending, a pattern and a link name no file.
            if name != end[0] and not re.search(r"[*?]|://", line[:end.end()].split()[-1]) and name not in missing:
                missing.append(name)
    return found, missing, other


def _listen(requests: tuple, process: system.Program, seen: Callable | None, timeout: float,
            threads: list[tuple], output: list[str], errors: list[str]) -> None:
    """Send one message through the app server of Codex, which takes sound, unlike `codex exec`.

    Its notifications arrive in `output` as the events of `codex exec --json`. `requests` are the parameters
    of the thread and of the turn.
    """
    thread, turn = requests
    incoming, outgoing = queue.Queue(), queue.Queue()

    def read():
        for line in process.stdout:
            incoming.put(line)
        incoming.put(None)

    def write():  # A thread of its own, so that a server that does not read cannot outlast the timeout.
        with suppress(OSError):
            try:
                while message := outgoing.get():
                    process.stdin.write(json.dumps(message) + "\n")
                    process.stdin.flush()
            finally:
                process.stdin.close()

    def emit(kind, **fields):
        event = {"type": kind, **fields}
        output.append(json.dumps(event) + "\n")
        if seen:
            with suppress(Exception):  # Watching must never break the work.
                seen(event)

    for name, target in (("stdout", read), ("stderr", lambda: errors.extend(process.stderr)), ("stdin", write)):
        threads.append((name, threading.Thread(target=target, daemon=True)))
        threads[-1][1].start()
    deadline = time.monotonic() + timeout
    own, usage = None, None
    outgoing.put({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "orchestra", "version": "1"}}})
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(process.args, timeout)
            try:
                line = incoming.get(timeout=min(0.5, left))  # Nothing can interrupt a long wait on Windows.
            except queue.Empty:
                continue
            if line is None:
                break
            message = next(_json_events(line), {})
            method, params = message.get("method"), message.get("params") or {}
            if method and "id" in message:  # The server asks for something, and nobody is here to answer.
                outgoing.put({"id": message["id"], "error": {"code": -32601, "message": "Orchestra cannot answer this."}})
            elif "error" in message and not method:
                emit("error", error=message["error"])
                break
            elif message.get("id") == 1:
                outgoing.put({"method": "initialized"})
                method = "thread/resume" if "threadId" in thread else "thread/start"
                outgoing.put({"id": 2, "method": method, "params": thread})
            elif message.get("id") == 2:
                own = message["result"]["thread"]["id"]
                emit("thread.started", thread_id=own)
                outgoing.put({"id": 3, "method": "turn/start", "params": {**turn, "threadId": own}})
            elif not own or params.get("threadId") != own:  # A subagent has a thread and a turn of its own.
                continue
            elif method in ("item/started", "item/completed"):
                item = params["item"]
                kind = re.sub("[A-Z]", lambda letter: "_" + letter[0].lower(), item["type"])
                emit(method.replace("/", "."), item={**item, "type": kind})
            elif method == "thread/tokenUsage/updated":
                total = params["tokenUsage"]["total"]
                usage = {"input_tokens": total["inputTokens"], "cached_input_tokens": total["cachedInputTokens"],
                         "output_tokens": total["outputTokens"]}
            elif method == "error" and not params.get("willRetry"):
                emit("error", error=params["error"])
            elif method == "turn/completed":
                status = params["turn"]["status"]
                if status == "completed":
                    emit("turn.completed", usage=usage)
                else:
                    emit("turn.failed", error=params["turn"].get("error") or {"message": status})
                break
    except BaseException:
        process.stop()  # Before its input ends: a server that leaves by itself would leave its programs behind.
        raise
    finally:
        outgoing.put(None)
    with suppress(subprocess.TimeoutExpired):
        process.wait(max(0, min(SERVER_EXIT_TIMEOUT, deadline - time.monotonic())))
    if process.poll() is None:
        process.stop()
    _abandon(process, threads)


def _run_codex_listener(task: dict, workspace: Path, prompt: str, session: Session) -> str:
    """_run_codex() for a message about sound. The files that the message names go along as audio."""
    named, missing, other = _sound_files(task.get("asked", prompt), workspace)  # What this message itself names.
    large = [path for path in named if os.path.getsize(path) > SOUND_BYTES]
    # With what this model has missed, so it gets those files too.
    files = [path for path in _sound_files(prompt, workspace)[0] if os.path.getsize(path) <= SOUND_BYTES]
    if missing:
        raise RuntimeError(f"Ses dosyası bulunamadı: {', '.join(missing)}")
    if other and not named:
        raise RuntimeError(f"Codex bu ses biçimini açamıyor: {', '.join(other)}. "
                           "Dosyayı wav, mp3, m4a, webm veya ogg olarak ver.")
    if large:
        raise RuntimeError(f"Codex en çok {SOUND_BYTES // 1_000_000} MB'lık ses alıyor: {', '.join(large)}. "
                           "Dosyayı mp3 veya m4a olarak ya da bölüm bölüm ver.")
    if not files and not session.id:
        raise RuntimeError("Dinlenecek ses dosyası yok. Mesajda bir wav, mp3, m4a, webm veya ogg dosyasının yolunu yaz.")
    thread = {"model": task["model"], "cwd": str(workspace), "sandbox": "read-only", "approvalPolicy": "never"}
    resumed = bool(session.id)
    if resumed:
        thread["threadId"] = session.id
    turn = {"input": [{"type": "text", "text": prompt}, *({"type": "localAudio", "path": path} for path in files)]}
    if task.get("effort"):
        turn["effort"] = task["effort"]
    # Without the last two Codex may hand the listening to a subagent, which does not get the sound.
    args = [_executable("codex"), "app-server", "-c", "analytics.enabled=false",
            "--disable", "multi_agent", "--disable", "multi_agent_v2"]
    result = _invoke(args, cwd=workspace, talk=partial(_listen, (thread, turn)), **_session_options(session))
    _count_codex(session, result.stdout, resumed)
    events = list(_json_events(result.stdout))
    if not any(event.get("type") == "turn.completed" for event in events):
        result.returncode = result.returncode or 1
        raise _process_error(result, _codex_error(result.stdout))
    answers = [event["item"].get("text", "") for event in events
               if event.get("type") == "item.completed" and event["item"]["type"] == "agent_message"]
    if not answers or not answers[-1].strip():
        raise RuntimeError("Codex boş sonuç döndürdü.")
    return answers[-1].strip()


def _run_codex(task: dict, workspace: Path, prompt: str, session: Session | None = None) -> str:
    if task.get("role") == "sound_engineer" and session:
        return _run_codex_listener(task, workspace, prompt, session)
    with tempfile.TemporaryDirectory(prefix="orchestra-codex-") as temporary:
        final_message = Path(temporary) / "response.txt"
        sandbox = "workspace-write" if task.get("write", False) else "read-only"
        args = [
            _executable("codex"), "exec", "-c", 'approval_policy="never"', "--skip-git-repo-check",
            "--disable", "multi_agent", "--disable", "multi_agent_v2",
            "-c", "analytics.enabled=false",  # Codex would send them after the answer, which waits for that.
            "--model", task["model"], "--sandbox", sandbox,
            "--output-last-message", str(final_message),
        ]
        if task.get("effort"):
            args.extend(["-c", f'model_reasoning_effort={json.dumps(task["effort"])}'])
        computer_use = task.get("role") == "computer_use" and not session
        if computer_use or session:
            args.append("--json")
        resumed = bool(session and session.id)
        if resumed:
            args.extend(["resume", session.id])
        result = _invoke([*args, "-"], cwd=workspace, prompt=prompt, **_session_options(session))
        if session:
            _count_codex(session, result.stdout, resumed)
        if result.returncode:
            raise _process_error(result, _codex_error(result.stdout))
        try:
            response = final_message.read_text(encoding="utf-8").strip()
        except OSError as error:
            raise RuntimeError("Codex sonuç dosyası okunamadı.") from error
        if not response:
            raise RuntimeError("Codex boş sonuç döndürdü.")
        if computer_use:
            status, _, observation = response.partition("\n")
            if not _used_ui(result.stdout) or status.strip() != "UI_OK" or not observation.strip():
                raise RuntimeError("Computer Use için başarılı cua_repl çağrısı ve doğrulama gerekli. " + response[:500])
            return observation.strip()
        return response


def _copy_selected_files(files: list[str], workspace: Path, directory: Path) -> None:
    workspace = workspace.resolve()
    for filename in files:
        relative = Path(filename)
        try:
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("invalid relative path")
            source = (workspace / relative).resolve(strict=True)
            if not source.is_relative_to(workspace) or not source.is_file():
                raise ValueError("expected a workspace file")
            destination = directory / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        except (OSError, ValueError, RuntimeError) as error:
            raise RuntimeError(f"Antigravity için dosya kopyalanamadı: {filename}") from error


def _staging_root() -> str | None:
    """Folder for staged copies. It must be outside the home folder, which the agent cannot read."""
    inside_home = Path(tempfile.gettempdir()).resolve().is_relative_to(Path.home().resolve())
    return system.SHARED_FOLDER if inside_home else None


def _project_files(workspace: Path) -> str:
    """The start of a project's file list, for a model that can open files but not look for them."""
    git = shutil.which("git")
    listing = git and _invoke([git, "-C", str(workspace), "ls-files", "-coz", "--exclude-standard"],
                              timeout=CATALOG_TIMEOUT)
    if listing and not listing.returncode:
        names = listing.stdout.split("\0")[:-1]
    else:
        def visible():
            for folder, folders, files in os.walk(workspace):
                folders[:] = sorted(name for name in folders if not name.startswith("."))
                yield from (Path(folder, name).relative_to(workspace).as_posix() for name in sorted(files))
        names = list(islice(visible(), LISTED_FILES + 1))
    more = ["… (liste kısaltıldı)"] if len(names) > LISTED_FILES else []
    return "\n".join([*names[:LISTED_FILES], *more])


def _run_antigravity(task: dict, workspace: Path, prompt: str, session: Session | None = None) -> str:
    write = task.get("write", False)
    if write and task.get("files"):
        raise RuntimeError("Antigravity yazma görevlerinde files kullanılamaz; görev çalışma alanında çalışır.")
    with tempfile.TemporaryDirectory(prefix="orchestra-agy-", dir=_staging_root()) as temporary:
        # The staged copies are gone after one run, so a session works in the project itself.
        directory = workspace if write or session else Path(temporary)
        if directory is not workspace:
            _copy_selected_files(task.get("files", []), workspace, directory)
        executable = _executable("antigravity")
        model = task["model"]
        effort = task.get("effort")
        # The catalogue takes seconds and agy refuses an unknown id itself, so messages with one skip it.
        if not session or effort or not re.fullmatch(r"[a-z0-9][a-z0-9._:/-]*", model):
            try:
                entries = _antigravity_model_entries(_antigravity_models(executable, Path(temporary)))
            except RuntimeError:
                entries = []
            if entries:
                model, effort = _resolve_antigravity_model(model, effort, entries)
        args = [
            executable, "--model", model, "--mode", "auto" if write else "plan", "--sandbox",
            "--output-format", "stream-json" if session else "json",
            "--print-timeout", "59m" if session else "14m",
        ]
        if effort:
            args.extend(["--effort", effort])
        if not write and task.get("role") != "computer_use":
            # Plan mode alone still reads any file and runs commands the user has allowed elsewhere.
            # Headless agy cannot ask either: an open request ends the turn with an empty answer,
            # while a refusal goes back to the model, which then works with the files it has.
            settings = {"permissions": {"deny": ["command(*)", f"read_file({Path.home()})"]}}
            if session:
                settings = {"permissions": {"deny": ["command(*)", "write_file(*)"]},
                            "allowNonWorkspaceAccess": False, "agentMode": ""}
                if not session.id:
                    prompt += ("\n\nBu modda komut çalıştıramaz, klasör listeleyemez ve proje klasörünün dışını "
                               "okuyamazsın. Dosyaları yoluyla aç. Proje dosyaları:\n" + _project_files(workspace))
            args.extend(["--settings", json.dumps(settings)])

        def ask(message: str) -> dict:
            resume = ["--conversation", session.id] if session and session.id else []
            result = _invoke([*args, *resume, "-p", message], cwd=directory, **_session_options(session))
            payload = _antigravity_payload(result, bool(session))
            if session and isinstance(used := payload.get("usage"), dict):
                session.spend(input=_amount(used, "input_tokens"), cached=_amount(used, "cache_read_tokens"),
                              output=_amount(used, "output_tokens"))
            return payload

        payload = ask(prompt)
        if session and not payload["response"]:
            # A tool that needs permission has ended the turn, but the conversation can go on without it.
            refused = ", ".join(sorted({str(action.get("action")) for action in payload.get("denied_actions") or []}))
            payload = ask(f"Yanıtın boş geldi. Bu modda izin verilmeyen bir araç çağırdın{refused and f' ({refused})'}. "
                          "Onu yeniden deneme. Proje klasörünün içinde kalarak işi bitir ve yanıtını yaz.")
        response = payload["response"]
        if not response:
            raise RuntimeError(
                "Antigravity boş sonuç döndürdü. Model büyük olasılıkla izin isteyen bir araç çağırdı; "
                "bu modda izin sorulamaz."
            )
        if task.get("role") == "computer_use" and not session:
            status, _, observation = response.partition("\n")
            if status.strip() != "UI_OK" or not observation.strip():
                raise RuntimeError("Computer Use için arayüz doğrulaması gerekli. " + response[:500])
            return observation.strip()
        return response


def _antigravity_payload(result: subprocess.CompletedProcess[str], stream: bool) -> dict:
    """Check the outcome that agy has printed, in a stream as the last line."""
    try:
        payload = json.loads(result.stdout.strip().rpartition("\n")[2] if stream else result.stdout)
    except ValueError as error:
        if result.returncode:
            raise _process_error(result) from error
        raise RuntimeError("Antigravity çıktısı JSON olarak okunamadı.") from error
    if stream and isinstance(payload, dict):
        payload = payload.get("result")
    if not isinstance(payload, dict):
        if result.returncode:
            raise _process_error(result)
        raise RuntimeError("Antigravity JSON çıktısı beklenen yapıda değil.")
    status = payload.get("status")
    if result.returncode or status != "SUCCESS":
        detail = payload.get("error") or (status if status != "SUCCESS" else "")
        raise _process_error(result, str(detail) if detail else "")
    response = payload.get("response")
    return {**payload, "response": response.strip() if isinstance(response, str) else ""}


def _error_detail(error: object) -> str:
    if isinstance(error, str):
        return error.strip()
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
        data = error.get("data")
        if isinstance(data, dict) and isinstance(data.get("message"), str) and data["message"].strip():
            return data["message"].strip()
        return json.dumps(error, ensure_ascii=False)
    return ""


def _opencode_write_config() -> dict:
    """Rules against losing work. OpenCode adds them to the user's settings, and the last rule that fits wins."""
    try:
        config = json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT") or "{}")
        own = config.get("permissions", [])
        if not isinstance(own, list):
            raise ValueError("permissions bir liste olmalı")
    except (ValueError, AttributeError) as error:
        raise RuntimeError(f"OPENCODE_CONFIG_CONTENT okunamadı: {error}") from error
    rules = [{"action": "shell", "resource": f"*git {options}{command}*", "effect": "deny"}
             for command in _LOSING_WORK for options in ("", "-* ")]
    return {**config, "permissions": [*own, *rules]}


def _run_opencode(task: dict, workspace: Path, prompt: str, session: Session | None = None) -> str:
    if task.get("effort"):
        raise RuntimeError("OpenCode görevleri effort parametresini desteklemez.")
    # The shared background server ignores the settings of a single run and outlives a timeout.
    args = [
        _executable("opencode"),
        "run",
        "--standalone",
        "--model", task["model"],
        "--format", "json",
        "--archived",
    ]
    if task.get("write", False):
        args.append("--auto")
        env = {"OPENCODE_CONFIG_CONTENT": json.dumps(_opencode_write_config())}
    else:
        # OpenCode has no read-only mode and lets a project redefine its agents. This agent has an
        # unpredictable name, and the project's own settings and plugins are not loaded.
        agent = f"orchestra-readonly-{uuid.uuid4().hex}"
        rules = [{"action": "*", "resource": "*", "effect": "deny"}] + [
            {"action": action, "resource": "*", "effect": "allow"}
            for action in ("read", "glob", "grep", "list")
        ]
        config = {"agents": {agent: {
            "mode": "primary", "description": "Orchestra read-only task", "permissions": rules,
        }}}
        args.extend(["--agent", agent])
        env = {"OPENCODE_CONFIG_CONTENT": json.dumps(config), "OPENCODE_DISABLE_PROJECT_CONFIG": "1"}
    if session and session.id:
        args.extend(["--session", session.id])
    result = _invoke([*args, "--", prompt], cwd=workspace, env=env, **_session_options(session))

    parts = []
    error_detail = ""
    saw_json = False
    for event in _json_events(result.stdout):
        saw_json = True
        event_type = event.get("type")
        if event_type == "text":
            part = event.get("part")
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        elif event_type == "step_finish" and session and isinstance(event.get("part"), dict):
            used = event["part"].get("tokens")
            cache = used.get("cache") if isinstance(used, dict) else None
            session.spend(input=_amount(used, "input") + _amount(cache, "write"), cached=_amount(cache, "read"),
                          output=_amount(used, "output") + _amount(used, "reasoning"))
        elif event_type == "error":
            detail = _error_detail(event.get("error"))
            if detail:
                error_detail = detail

    if result.returncode:
        raise _process_error(result, error_detail)
    if error_detail:
        raise ProviderError(f"opencode çalıştırma hatası: {error_detail}", error_detail)
    response = "".join(parts).strip()
    if not response:
        if not saw_json and result.stdout.strip():
            raise RuntimeError("OpenCode çıktısı JSON olarak okunamadı.")
        raise RuntimeError("OpenCode boş sonuç döndürdü.")
    return response


def _git_folders(workspace: Path) -> list[str]:
    """Where git keeps the history of a project. A linked worktree has it outside its own folder."""
    git = shutil.which("git")
    found = git and _invoke([git, "-C", str(workspace), "rev-parse", "--path-format=absolute", "--git-dir",
                             "--git-common-dir"], timeout=CATALOG_TIMEOUT)
    return sorted(set(found.stdout.splitlines())) if found and not found.returncode else []


def _guides(workspace: Path) -> str:
    """The project's instructions, which the restricted mode of Claude Code does not load by itself.

    Their text spares the agent a step. A file that is long, unreadable or a link out of the project is only named.
    """
    texts, names, seen = [], [], set()
    for name in ("CLAUDE.md", "AGENTS.md"):
        if not (workspace / name).is_file():
            continue
        path = (workspace / name).resolve()
        if path in seen:  # One is often a link to the other.
            continue
        seen.add(path)
        try:
            text = path.read_text(encoding="utf-8").strip() if path.is_relative_to(workspace.resolve()) else None
        except (OSError, ValueError):
            text = None
        if text is None or len(text) > GUIDE_CHARS:
            names.append(name)
        elif text:
            texts.append(f"\n\nProjenin talimatları ({name}):\n{text}")
    return "".join(texts) + (f"\n\nİşe başlamadan önce projenin talimatlarını oku: {', '.join(names)}" if names else "")


def _run_claude(task: dict, workspace: Path, prompt: str, session: Session | None = None) -> str:
    allowed = ["WebSearch", "WebFetch"] if task.get("role") == "research" else ["WebSearch"]
    tools = ["Read", "Grep", "Glob", *allowed]
    settings = {}
    if task.get("write", False):
        if system.WINDOWS:
            raise RuntimeError("Claude Code'un sandbox'ı Windows'ta yalnızca WSL2 içinde çalışır, bu yüzden Claude rolleri "
                               "burada dosya değiştiremez. Yazma işini başka araçtaki bir role ver.")
        tools += ["Edit", "Write", "NotebookEdit", "Bash"]
        # Commands may write to the project only and reach no network. Without the sandbox none may run, so it is
        # the limit and every command may start in it. By itself it would still ask about one with `$?`.
        allowed.append("Bash")
        settings["sandbox"] = {
            "enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
            "filesystem": {"denyWrite": [*_git_folders(workspace), f"{workspace}/**/.git"]},
        }
    args = [
        # Only the listed tools, only inside the project, and none of the user's hooks, plugins and servers.
        _executable("claude"), "-p", "--restricted", "--strict-mcp-config",
        "--model", task["model"], "--tools", ",".join(tools), "--allowedTools", ",".join(allowed),
        "--permission-mode", "acceptEdits" if task.get("write", False) else "dontAsk", "--permission-prompts", "none",
        "--settings", json.dumps(settings), "--output-format", "stream-json", "--verbose",
    ]
    if task.get("effort"):
        args.extend(["--effort", task["effort"]])
    if session and session.id:
        args.extend(["--resume", session.id])
    else:
        prompt += _guides(workspace)
    if not session:
        args.append("--no-session-persistence")
    # A command that goes on in the background would outlive the answer.
    env = {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1", "BASH_DEFAULT_TIMEOUT_MS": str(_CLAUDE_COMMAND_TIMEOUT)}
    result = _invoke(args, cwd=workspace, prompt=prompt, env=env, **_session_options(session))
    outcome = next((event for event in _json_events(result.stdout) if event.get("type") == "result"), {})
    used = outcome.get("usage")
    if session and isinstance(used, dict):
        session.spend(input=_amount(used, "input_tokens") + _amount(used, "cache_creation_input_tokens"),
                      cached=_amount(used, "cache_read_input_tokens"), output=_amount(used, "output_tokens"))
    answer = outcome.get("result")
    answer = answer.strip() if isinstance(answer, str) else ""
    if result.returncode or outcome.get("is_error"):
        errors = outcome.get("errors")
        errors = "; ".join(map(str, errors)) if isinstance(errors, list) else ""
        # Without `is_error` the result is what the agent has said.
        raise _process_error(result, answer or errors, f"{answer if outcome.get('is_error') else ''}\n{errors}")
    if not outcome:
        raise RuntimeError("Claude çıktısı JSON olarak okunamadı.")
    if not answer:
        raise RuntimeError("Claude boş sonuç döndürdü.")
    return answer
