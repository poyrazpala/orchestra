#!/usr/bin/env python3
"""Put the Chief in charge of a Claude Code chat, and pause Orchestra when the user picks a model with /model.

Claude Code starts this file when a chat opens, before every message of the user and after a change
of the model, once `orchestra hook install --host claude` has registered it. It reads a JSON
description of the event from stdin and answers on stdout, where it can add a text for the model. An
error must never hold up the user's work, so it ends in an empty answer.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # Isolated Python looks for modules nowhere else.

from hooks.agy_hook import (QUOTES, WINDOWS, agent_name, asks_to_open, chat_folder, chief_rules, orchestra_command, opened, orchestra_home, partners,
                            roster, typed_choice, write_json)


EVENTS = ("SessionStart", "UserPromptSubmit", "PostModelSwitch")
STATE = "hook.json"
TAIL = 1024 * 1024
REPLACED = "Bu sohbetteki önceki Orchestra talimatlarının yerine artık şunlar geçerli.\n"
ENDED = (
    "Orchestra bu sohbette artık açık değil. Önceki Orchestra rol atamaları geçerli değil: işi Chief'e, başka bir "
    "sağlayıcıya veya başka bir modele devretme, seçili modelle kendin yap. Kullanıcı /orchestra yazana kadar böyle "
    "devam et."
)
REOPENED = "Orchestra yeniden açıldı."
PAUSED = "Orchestra duraklatıldı, çünkü /model ile tek bir model seçtin. Tekrar açmak için /orchestra yaz."
WAIT = (
    "Komutu tek başına ve run_in_background true ile başlat, çünkü iş dakikalar sürebilir. Bash sandbox'ı açıksa "
    "sandbox dışında çalıştır (dangerouslyDisableSandbox true). Bitince bildirim gelir ve yanıt çıktı dosyasındadır. "
    "O zamana kadar dosyayı yoklama, sonucu tahmin etme ve aynı mesajı ikinci kez gönderme."
)
CHIEF = """Orchestra açık ve bu sohbetin Chief'i sensin: kullanıcıyla sen konuşursun, işi kıdemli mühendis gibi \
baştan sona sen yönetirsin. Alt ajanların aşağıda. Kullanıcı işin onlara verilmesini ve bu modelleri açıkça istedi.
{agents}
{rules}
- Bir role iş vermek için Bash ile şu komutu çalıştır: {command} agent ROL 'mesaj' --host claude
  {wait} Dosya değiştirecek, komut veya test çalıştıracak ya da görsel üretecek işte --write, yalnız rolün önceki \
işiyle hiç ilgisi olmayan işte --new ekle. {quotes} Yalnızca okuyan ajanlar aynı anda çalışabilir; --write \
alan ajan çalışırken başka ajan başlatma ve dosyalara dokunma. Bu roller için Agent aracını kullanma."""
MESSENGER = """Orchestra açık ve bu sohbetin Chief'i ayrı bir oturumda çalışıyor: {chief}. Sen yalnızca aracısın. \
Kullanıcının mesajı iletilmek üzere kaydedildi. Şu komut onu Chief'e iletir ve yanıtını yazar:
{command} chief --host claude
- Kullanıcının mesajını komuta yazma, komut onu kayıttan alır.
- {wait}
- İstek dosya değişikliği, komut veya test gerektiriyorsa --write ekle. Chief bu sohbeti görmez: mesajda görsel ya da \
ek varsa veya daha önce burada başka bir iş konuşulduysa gerekenleri --note 'açıklama' ile anlat.
- Komutun yazdığı yanıtı kullanıcıya kelimesi kelimesine göster: özetleme, kısaltma, değiştirme, yorum ekleme. \
[orchestra] ile başlayan durum satırlarını gösterme. Hata çıkarsa hatayı göster. İşi kendin yapma.
- Kullanıcının sonraki her mesajında da böyle yap."""
# The end of the command starts a turn of its own, in which a smaller model likes to sum the answer up.
RELAY = (
    "Bu, `orchestra chief` komutunun sonuysa yanıtın yalnızca çıktıdaki Chief yanıtının kelimesi kelimesine kopyası olsun: "
    "özetleme, yeniden yazma, giriş veya yorum ekleme. Çıktı kesilmişse önce dosyanın tamamını oku. [orchestra] ile başlayan "
    "durum satırlarını gösterme."
)
NEXT_MESSAGE = "Bu mesaj da kaydedildi. Chief'e ilet ve yanıtını olduğu gibi göster: {command} chief --host claude"


IF_THERE = "import os, runpy, sys; os.path.isfile(sys.argv[1]) and runpy.run_path(sys.argv[1], run_name='__main__')"


def profile_path():
    return orchestra_home() / "claude-orchestra.json"


def config_folder():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude")).expanduser()


def hooks_path():
    return config_folder() / "settings.json"


def read_settings():
    try:
        content = hooks_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    settings = json.loads(content) if content.strip() else {}
    hooks = settings.get("hooks", {}) if isinstance(settings, dict) else None
    if not isinstance(hooks, dict) or not all(isinstance(groups, list) for groups in hooks.values()):
        raise ValueError(f"Beklenmeyen biçim, dosya değiştirilmedi. {hooks_path()}")
    return settings


def _script(handler):
    """The file that a hook starts, if it is this one or a copy of it in another checkout."""
    try:
        words = handler["args"] if "args" in handler else shlex.split(handler["command"])
        return next((Path(word) for word in words if Path(word).parts[-2:] == ("hooks", "claude_hook.py")), None)
    except (ValueError, LookupError, TypeError):
        return None


def is_installed():
    try:
        hooks = read_settings()["hooks"]
        return all(any(script and script.is_file() for group in hooks[event] for script in map(_script, group["hooks"]))
                   for event in EVENTS)
    except (OSError, ValueError, LookupError, TypeError):
        return False


def _without_own(hooks):
    """The hooks of the user. A group or an event that only held this hook goes away with it."""
    left = {}
    for event, groups in hooks.items():
        kept = []
        for group in groups:
            handlers = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(handlers, list) or not any(map(_script, handlers)):
                kept.append(group)
            elif others := [handler for handler in handlers if not _script(handler)]:
                kept.append({**group, "hooks": others})
        if kept or not groups:
            left[event] = kept
    return left


def install():
    settings = read_settings()
    # Claude Code would hold back every message if the hook ended with code 2, as Python does without its file.
    script = str(Path(__file__).resolve())
    if WINDOWS:  # Started without a shell, because that is Git Bash on one computer and PowerShell on another.
        start = {"command": sys.executable, "args": ["-I", "-S", "-c", IF_THERE, script]}
    else:
        start = {"command": shlex.join(["python3", "-I", "-S", script]) + " || true"}
    entry = {"hooks": [{"type": "command", **start, "timeout": 10}]}
    hooks = _without_own(settings.get("hooks", {}))
    write_json(hooks_path(), {**settings, "hooks": {**hooks, **{event: [*hooks.get(event, []), entry] for event in EVENTS}}})


def remove():
    settings = read_settings()
    hooks = settings.pop("hooks", {})
    left = _without_own(hooks)
    if left != hooks:
        write_json(hooks_path(), {**settings, "hooks": left} if left else settings)


def same_model(wanted, running):
    """Is this the model that a role names? Either side can be a full id or an alias, which is a part of the id."""
    wanted, running = (name.lower().partition("[")[0] for name in (wanted, running))
    return running.startswith(wanted) or wanted in running.split("-") or running in wanted.split("-")


def chat_model(event, state):
    """The model that the chat runs, or None if nobody has named it yet."""
    if state.get("model"):
        return state["model"]
    try:
        with open(event["transcript_path"], "rb") as handle:
            handle.seek(max(0, os.fstat(handle.fileno()).st_size - TAIL))
            lines = handle.read().decode("utf-8", "replace").splitlines()
    except (OSError, LookupError, TypeError):
        lines = []
    for line in reversed(lines):
        try:
            row = json.loads(line)
            if row["type"] == "assistant" and not row.get("isSidechain") and row["message"]["model"].startswith("claude"):
                return row["message"]["model"]
        except (ValueError, LookupError, TypeError, AttributeError):
            continue
    try:
        return read_settings().get("model")
    except (OSError, ValueError):
        return None


def saved_efforts():
    """The effort that /model or /effort has saved for each model. Claude Code does not report this change to a hook."""
    try:
        saved = read_settings().get("modelSettings") or {}
        return {model: own["effortLevel"] for model, own in saved.items() if own.get("effortLevel")}
    except (OSError, ValueError, AttributeError):
        return None


def choice_when_activated():
    """What the profile keeps to notice a later choice of a model or an effort."""
    return {"efforts_when_activated": saved_efforts(), "activated_at": time.time_ns() // 1_000_000}


def has_chosen(profile):
    """Has the user chosen a model or an effort since Orchestra was activated, even the same one again?"""
    before, now = profile["efforts_when_activated"], saved_efforts()
    return None not in (before, now) and before != now or typed_choice(config_folder() / "history.jsonl", profile["activated_at"])


def lead(roles, event, state, folder, request=None):
    """Tell the chat once that it is the Chief, or have it pass every message on to the Chief's own session."""
    chief = roles.get("chief") or roles.get("chef")
    command = orchestra_command()
    model = chat_model(event, state)
    here = not chief or (chief["provider"] == "claude" and (not model or same_model(chief["model"], model)))
    if here:
        text = CHIEF.format(agents=roster(roles, partners("claude")), rules=chief_rules(), command=command, wait=WAIT, quotes=QUOTES)
    else:
        text = MESSENGER.format(chief=agent_name(chief), command=command, wait=WAIT)
        if request:
            with (folder / "messages.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(request) + "\n")
    state["relays"] = not here
    # The number changes with the roles, so a chat that knows older ones gets the text again.
    told, state["told"] = state.get("told"), hashlib.sha256(text.encode()).hexdigest()[:8]
    if told == state["told"]:
        return "" if here else NEXT_MESSAGE.format(command=command)
    return (REPLACED if told else "") + text


def answer(event):
    if os.environ.get("ORCHESTRA_TASK") or event.get("agent_id"):
        return {}  # A task that Orchestra started, or a subagent.
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk"):
        return {}  # `claude -p` and other programs expect the answer of the model that they asked.
    path, name = profile_path(), event["hook_event_name"]
    profile = json.loads(path.read_text(encoding="utf-8"))
    roles = profile["roles"]
    active = bool(profile["active"] and roles)
    folder = chat_folder("claude", event["session_id"])
    try:
        before = json.loads((folder / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        before = {}
    opens = name == "UserPromptSubmit" and bool(roles) and asks_to_open(event["prompt"])
    if not active and not before and not opens:
        return {}  # Orchestra has nothing to do with this chat.
    state, text, notice = dict(before), "", {}
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if name == "PostModelSwitch":
        state["model"] = event["to_model"]
        if active and event["source"] not in ("auto", "resume"):  # Those are changes by Claude Code itself.
            write_json(path, {**profile, "active": False, "paused_by": "model"})
            notice = {"systemMessage": PAUSED}
    elif name == "SessionStart":
        state["model"] = event.get("model") or state.get("model")
        if event["source"] == "compact" and state.pop("told", None) and active:
            text = lead(roles, event, state, folder)  # The summary has replaced what the chat was told.
    elif name == "UserPromptSubmit":
        request = event["prompt"].strip()
        if opens:
            write_json(path, {**profile, "active": True, "paused_by": None, **choice_when_activated()})
            notice = {} if active else {"systemMessage": REOPENED}
        elif active:
            if "activated_at" not in profile:  # Saved by a version that did not keep it.
                write_json(path, {**profile, **choice_when_activated()})
            elif has_chosen(profile):
                write_json(path, {**profile, "active": False, "paused_by": "model"})
                active, notice = False, {"systemMessage": PAUSED}
        if opens or request.startswith("/orchestra"):
            state.pop("told", None)  # The user wants to be sure, so the next message says it again.
            text = "" if request.startswith("/") else opened("claude")  # The skill of /orchestra shows the roles itself.
        elif re.match(r"<(task-notification|[\w-]*message)\b", request):
            # A background command or another session has written this.
            text = RELAY if active and state.get("relays") and request.startswith("<task") else ""
        elif active:
            text = lead(roles, event, state, folder, request)
        elif state.pop("told", None):
            text = ENDED
    if state != before:
        write_json(folder / STATE, state)
    if text:
        notice["hookSpecificOutput"] = {"hookEventName": name, "additionalContext": text}
    return notice


if __name__ == "__main__":
    try:
        result = answer(json.loads(sys.stdin.buffer.read()))
    except Exception:
        result = {}
    print(json.dumps(result))  # Plain ASCII, whatever the code page is.
