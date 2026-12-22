"""Run one task through its explicitly selected provider and model."""

import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
import uuid


CATALOG_TIMEOUT = 30
TASK_TIMEOUT = 900
STOP_GRACE = 2

_running: set[subprocess.Popen] = set()
_cancelled = False


def _executable(provider: str) -> str:
    commands = {
        "codex": "codex",
        "antigravity": "agy",
        "opencode": "opencode",
    }
    command = commands.get(provider)
    if not command:
        raise RuntimeError(f"Bilinmeyen sağlayıcı: {provider}")
    executable = shutil.which(command)
    if not executable and provider == "antigravity":
        executable = shutil.which(str(Path.home() / ".local" / "bin" / command))
    if not executable and provider == "opencode":
        for candidate in (
            Path.home() / ".opencode" / "bin" / command,
            Path("/opt/homebrew/bin") / command,
            Path.home() / ".local" / "bin" / command,
        ):
            executable = shutil.which(str(candidate))
            if executable:
                break
    if not executable:
        raise RuntimeError(f"{command} komutu bulunamadı.")
    return str(Path(executable).absolute())


def _signal(pid: int, number: int) -> bool:
    try:
        os.kill(pid, number)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _stop(process: subprocess.Popen) -> None:
    """Stop a tool and every program it has started.

    The `codex` command is a wrapper and OpenCode moves its server to another process group, so
    stopping only the first process or its group would leave the agent editing files.
    """
    children = {}
    try:
        listing = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout
    except OSError:
        listing = ""
    for line in listing.splitlines():
        pid, parent = map(int, line.split())
        children.setdefault(parent, []).append(pid)
    tree = [process.pid]
    for pid in tree:  # Grows while it is read.
        tree.extend(children.get(pid, ()))
    for number in (signal.SIGTERM, signal.SIGKILL):
        tree = [pid for pid in tree if _signal(pid, number)]
        deadline = time.monotonic() + STOP_GRACE
        while tree and time.monotonic() < deadline:
            time.sleep(0.05)
            process.poll()
            tree = [pid for pid in tree if _signal(pid, 0)]


def cancel() -> None:
    """Stop every running tool and let no other one start, because the user has ended the run."""
    global _cancelled
    _cancelled = True
    for process in tuple(_running):
        _stop(process)


def _invoke(
    args: list[str],
    *,
    cwd: Path | None = None,
    prompt: str | None = None,
    timeout: float = TASK_TIMEOUT,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    command = Path(args[0]).name
    try:
        with subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL if prompt is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
        ) as process:
            _running.add(process)
            try:
                if _cancelled:
                    raise RuntimeError(f"{command} başlatılmadı, çalışma iptal edildi.")
                stdout, stderr = process.communicate(prompt, timeout=timeout)
            except BaseException:
                _stop(process)
                raise
            finally:
                _running.discard(process)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"{command} {timeout} saniye içinde yanıt vermedi.") from error
    except OSError as error:
        raise RuntimeError(f"{command} başlatılamadı: {error}") from error
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def _process_error(result: subprocess.CompletedProcess[str], detail: str = "") -> RuntimeError:
    command = Path(result.args[0]).name
    details = detail or result.stderr.strip() or result.stdout.strip()
    return RuntimeError(f"{command} çalıştırma hatası ({result.returncode}): {details[-1200:]}")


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
        rows.append({"model": slug, "efforts": efforts})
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
    raise RuntimeError(f"Bilinmeyen sağlayıcı: {provider}")


def run_task(task: dict, workspace: Path, prompt: str) -> str:
    provider = task["provider"]
    runners = {"codex": _run_codex, "antigravity": _run_antigravity, "opencode": _run_opencode}
    if provider not in runners:
        raise RuntimeError(f"Bilinmeyen sağlayıcı: {provider}")
    answer = runners[provider](task, workspace, prompt)
    # An answer cut inside an emoji holds half a character, which cannot be written to a file.
    return answer.encode("utf-8", "replace").decode("utf-8")


def _used_ui(events: str) -> bool:
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or event.get("type") != "item.completed":
            continue
        item = event.get("item")
        if (isinstance(item, dict) and item.get("type") == "mcp_tool_call"
                and item.get("server") == "cua_repl" and item.get("tool") == "js"
                and item.get("status") == "completed" and not item.get("error")):
            return True
    return False


def _run_codex(task: dict, workspace: Path, prompt: str) -> str:
    with tempfile.TemporaryDirectory(prefix="orchestra-codex-") as temporary:
        final_message = Path(temporary) / "response.txt"
        sandbox = "workspace-write" if task.get("write", False) else "read-only"
        args = [
            _executable("codex"), "exec", "-c", 'approval_policy="never"', "--skip-git-repo-check",
            "--disable", "multi_agent", "--disable", "multi_agent_v2",
            "--model", task["model"], "--sandbox", sandbox,
            "--output-last-message", str(final_message),
        ]
        if task.get("effort"):
            args.extend(["-c", f'model_reasoning_effort={json.dumps(task["effort"])}'])
        computer_use = task.get("role") == "computer_use"
        if computer_use:
            args.append("--json")
        result = _invoke([*args, "-"], cwd=workspace, prompt=prompt)
        if result.returncode:
            raise _process_error(result)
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
    return "/tmp" if inside_home else None


def _run_antigravity(task: dict, workspace: Path, prompt: str) -> str:
    write = task.get("write", False)
    if write and task.get("files"):
        raise RuntimeError("Antigravity yazma görevlerinde files kullanılamaz; görev çalışma alanında çalışır.")
    with tempfile.TemporaryDirectory(prefix="orchestra-agy-", dir=_staging_root()) as temporary:
        directory = workspace if write else Path(temporary)
        if not write:
            _copy_selected_files(task.get("files", []), workspace, directory)
        executable = _executable("antigravity")
        model = task["model"]
        effort = task.get("effort")
        try:
            entries = _antigravity_model_entries(_antigravity_models(executable, Path(temporary)))
        except RuntimeError:
            entries = []
        if entries:
            model, effort = _resolve_antigravity_model(model, effort, entries)
        args = [
            executable, "--model", model, "--mode", "auto" if write else "plan", "--sandbox",
            "--output-format", "json", "--print-timeout", "14m",
        ]
        if effort:
            args.extend(["--effort", effort])
        if not write and task.get("role") != "computer_use":
            # Plan mode alone still reads any file and runs commands the user has allowed elsewhere.
            # Headless agy cannot ask either: an open request ends the turn with an empty answer,
            # while a refusal goes back to the model, which then works with the staged files.
            denied = ["command(*)", f"read_file({Path.home()})"]
            args.extend(["--settings", json.dumps({"permissions": {"deny": denied}})])
        # The /model hook must not take a delegated run for the user's own chat.
        result = _invoke([*args, "-p", prompt], cwd=directory, env={**os.environ, "ORKESTRA_TASK": "1"})
        try:
            payload = json.loads(result.stdout)
        except ValueError as error:
            if result.returncode:
                raise _process_error(result) from error
            raise RuntimeError("Antigravity çıktısı JSON olarak okunamadı.") from error
        if not isinstance(payload, dict):
            raise RuntimeError("Antigravity JSON çıktısı beklenen yapıda değil.")
        status = payload.get("status")
        if result.returncode or status != "SUCCESS":
            detail = payload.get("error") or (status if status != "SUCCESS" else "")
            raise _process_error(result, str(detail) if detail else "")
        response = payload.get("response")
        if not isinstance(response, str) or not response.strip():
            raise RuntimeError(
                "Antigravity boş sonuç döndürdü. Model büyük olasılıkla izin isteyen bir araç çağırdı; "
                "bu modda izin sorulamaz."
            )
        response = response.strip()
        if task.get("role") == "computer_use":
            status, _, observation = response.partition("\n")
            if status.strip() != "UI_OK" or not observation.strip():
                raise RuntimeError("Computer Use için arayüz doğrulaması gerekli. " + response[:500])
            return observation.strip()
        return response


def _opencode_error_detail(error: object) -> str:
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


def _run_opencode(task: dict, workspace: Path, prompt: str) -> str:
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
    env = None
    if task.get("write", False):
        args.append("--auto")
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
        env = {**os.environ, "OPENCODE_CONFIG_CONTENT": json.dumps(config),
               "OPENCODE_DISABLE_PROJECT_CONFIG": "1"}
    result = _invoke([*args, "--", prompt], cwd=workspace, env=env)

    parts = []
    error_detail = ""
    saw_json = False
    for raw in result.stdout.splitlines():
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
                parts.append(part["text"])
        elif event_type == "error":
            detail = _opencode_error_detail(event.get("error"))
            if detail:
                error_detail = detail

    if result.returncode:
        raise _process_error(result, error_detail)
    if error_detail:
        raise RuntimeError(f"opencode çalıştırma hatası: {error_detail}")
    response = "".join(parts).strip()
    if not response:
        if not saw_json and result.stdout.strip():
            raise RuntimeError("OpenCode çıktısı JSON olarak okunamadı.")
        raise RuntimeError("OpenCode boş sonuç döndürdü.")
    return response
