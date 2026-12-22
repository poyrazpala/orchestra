#!/usr/bin/env python3
"""Pause Orchestra in Antigravity when the user picks a single model with /model.

Antigravity starts this file before every model call, after `orkestra hook install` has registered
it. It reads a JSON description of the call from stdin and answers on stdout, where it can add a
message to the chat. An error must never hold up the user's work, so it ends in an empty answer.
"""
import json
import os
from pathlib import Path
import re
import shlex
import sys
from tempfile import NamedTemporaryFile


NAME = "orkestra-model-pause"
# Antigravity adds this sentence below the user's message. A new chat starts with "from None to".
SWITCH = re.compile(r"The user changed setting `Model Selection` from (?!None to )")
NOTE_TAG = "[ORKESTRA_PAUSED]"
# The terminal shows a hook's message only to the model, so the model has to tell the user.
NOTE = (
    f"{NOTE_TAG} Kullanıcı /model ile tek bir model seçti; Orkestra duraklatıldı. Bu sohbetteki önceki "
    "Orkestra rol atamaları artık geçerli değil. İşi Chief'e, başka bir sağlayıcıya veya başka bir modele "
    "devretme; seçili modelle yap. Alt ajan gerekirse o da seçili modeli kullansın. Kullanıcı /orchestra "
    "yazana kadar böyle devam et. Yanıtına tek cümleyle başla: Orkestra duraklatıldı, tekrar açmak için "
    "/orchestra yaz. İstenen yanıt biçimi buna yer bırakmıyorsa bu cümleyi yazma."
)


def profile_path():
    home = Path(os.environ.get("ORKESTRA_HOME") or (Path.home() / ".orkestra")).expanduser()
    return home / "agy-orchestra.json"


def selected_model():
    """The model that /model saved last, or None."""
    try:
        settings = json.loads((Path.home() / ".gemini/antigravity-cli/settings.json").read_text(encoding="utf-8"))
        return settings["model"] or None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_json(path, data):
    path = Path(os.path.realpath(path))  # A link, for example into a dotfiles folder, stays a link.
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def newest_message(transcript):
    """The user's newest message together with the notes that Antigravity added below it."""
    for line in reversed(transcript.splitlines()):
        if b"USER_INPUT" not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("type") == "USER_INPUT":
            return str(row.get("content"))
    return ""


def answer(event):
    if os.environ.get("ORKESTRA_TASK") or event.get("rootConversationId") != event.get("conversationId"):
        return {}  # A task that Orchestra started, or a subagent: the user does not pick models there.
    path = profile_path()
    profile = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profile["roles"], dict) or not profile["roles"]:
        return {}
    first_call = event["invocationNum"] == 0
    transcript = Path(event["transcriptPath"]).read_bytes() if first_call else b""
    request, _, notes = newest_message(transcript).rpartition("</USER_REQUEST>")
    if profile["active"]:
        # The settings also show a choice made before the first message or during a turn.
        before, now = profile.get("model_when_activated"), selected_model()
        if not SWITCH.search(notes) and (not before or not now or before == now):
            return {}
        write_json(path, {**profile, "active": False, "paused_by": "model"})
    else:
        # A chat that has run `orkestra roles` still carries the roles from before the pause.
        told = transcript.rfind(b"orkestra roles") <= transcript.rfind(NOTE_TAG.encode())
        if profile["paused_by"] != "model" or told or "/orchestra" in request:
            return {}
    return {"injectSteps": [{"systemMessage": {"systemMessage": NOTE}}]}


def hooks_path():
    return Path.home() / ".gemini" / "config" / "hooks.json"


def read_hooks():
    try:
        content = hooks_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    hooks = json.loads(content) if content.strip() else {}
    if not isinstance(hooks, dict):
        raise ValueError(f"Beklenmeyen biçim, dosya değiştirilmedi. {hooks_path()}")
    return hooks


def is_installed():
    try:
        command = read_hooks()[NAME]["PreInvocation"][0]["command"]
        return Path(shlex.split(command)[-1]).is_file()
    except (OSError, ValueError, LookupError, TypeError):
        return False


def install():
    # -I and -S keep modules in the current folder and site packages out, and start faster.
    command = shlex.join(["python3", "-I", "-S", str(Path(__file__).resolve())])
    entry = {"PreInvocation": [{"type": "command", "command": command, "timeout": 10}]}
    write_json(hooks_path(), {**read_hooks(), NAME: entry})


def remove():
    hooks = read_hooks()
    if hooks.pop(NAME, None) is None:
        return
    if hooks:
        write_json(hooks_path(), hooks)
    else:
        hooks_path().unlink()


if __name__ == "__main__":
    try:
        result = answer(json.load(sys.stdin))
    except Exception:
        result = {}
    print(json.dumps(result, ensure_ascii=False))
