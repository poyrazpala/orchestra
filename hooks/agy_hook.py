#!/usr/bin/env python3
"""Put the Chief in charge of an Antigravity chat, and pause Orchestra when the user picks a model with /model.

Antigravity starts this file before every model call, after `orchestra hook install` has registered
it. It reads a JSON description of the call from stdin and answers on stdout, where it can add a
message to the chat. An error must never hold up the user's work, so it ends in an empty answer.
It runs isolated and cannot import its neighbours; what they and the hook for Claude Code share with it is
defined here.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys
from tempfile import NamedTemporaryFile
import time


ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
NAME = "orchestra-model-pause"
# Antigravity adds this sentence below the user's message. A new chat starts with "from None to".
SWITCH = re.compile(r"The user changed setting `Model Selection` from (?!None to )")
NOTE_TAG = "[ORCHESTRA_PAUSED]"
# The terminal shows a hook's message only to the model, so the model has to tell the user.
NOTE = (
    f"{NOTE_TAG} Kullanıcı /model ile tek bir model seçti; Orchestra duraklatıldı. Bu sohbetteki önceki "
    "Orchestra rol atamaları artık geçerli değil. İşi Chief'e, başka bir sağlayıcıya veya başka bir modele "
    "devretme; seçili modelle yap. Alt ajan gerekirse o da seçili modeli kullansın. Kullanıcı /orchestra "
    "yazana kadar böyle devam et. Yanıtına tek cümleyle başla: Orchestra duraklatıldı, tekrar açmak için "
    "/orchestra yaz. İstenen yanıt biçimi buna yer bırakmıyorsa bu cümleyi yazma."
)
CHIEF_TAG = "[ORCHESTRA_CHIEF]"
# Antigravity sums up a long chat, so the model gets the whole text again after this many bytes.
MEMORY = 300_000
CHIEF = """Orchestra açık ve bu sohbetin Chief'i sensin: kullanıcıyla sen konuşursun, işi kıdemli mühendis gibi \
baştan sona sen yönetirsin. Alt ajanların (modellerini kullanıcı seçti):
{agents}
{rules}
- Bir role iş vermek için şu komutu çalıştır: {command} agent ROL 'mesaj' --host antigravity
  {outside} Dosya değiştirecek, komut veya test çalıştıracak ya da görsel üretecek işte --write, yalnız rolün önceki \
işiyle hiç ilgisi olmayan işte --new ekle. {quotes} İş dakikalar sürebilir: komut bitene kadar bekle ve aynı \
mesajı ikinci kez gönderme. Bu roller için invoke_subagent kullanma."""
MESSENGER = """Orchestra açık ve bu sohbetin Chief'i ayrı bir oturumda çalışıyor: {chief}. Sen yalnızca aracısın. \
Kullanıcının mesajı iletilmek üzere kaydedildi. Şu komut onu Chief'e iletir ve yanıtını yazar:
{command} chief --host antigravity
- {outside}
- İstek dosya değişikliği, komut veya test gerektiriyorsa --write ekle. Chief bu sohbeti görmez: mesajda görsel ya da \
ek varsa veya daha önce burada başka bir iş konuşulduysa gerekenleri --note 'açıklama' ile anlat.
- Chief alt ajanlarını da çalıştırdığı için yanıt dakikalar sürebilir. Komut bitene kadar bekle, ikinci kez başlatma.
- Komutun yazdığı yanıtı kullanıcıya olduğu gibi göster: kısaltma, değiştirme, yorum ekleme. [orchestra] ile \
başlayan durum satırlarını gösterme. Hata çıkarsa hatayı göster. İşi kendin yapma.
- Kullanıcının sonraki her mesajında da böyle yap."""
# Its sandbox lets no provider through, and a first try inside it would cost a model call.
OUTSIDE = "Komutu tek başına ve sandbox dışında çalıştır (BypassSandbox true)."
NEXT_MESSAGE = "Bu mesaj da kaydedildi. Chief'e ilet ve yanıtını olduğu gibi göster: {command} chief --host antigravity"


# The roles that cannot have a second model of a kind.
NO_SECOND_MODEL = {"fallbacks": ("chief",), "partners": ("chief", "computer_use")}
PARTNER_RULE = ("- Eşi olan rolden iki yanıt gelir: ortak bulguları birleştir, ayrıldıkları yeri kanıta bakarak "
                "kendin karara bağla.")
# The roles that listen to and watch what others have made.
MEDIA_ROLES = ("sound_engineer", "video_engineer")


# PowerShell before version 7.3 loses a " inside a message.
QUOTES = "Mesajda ' yerine ’" + (' ve " yerine ”' if WINDOWS else "") + " yaz."


def bare(path):
    """A path on Windows that cmd.exe, PowerShell and Git Bash read without quotes, each of which treats them differently."""
    plain = r"[\w:\\.~-]+"
    if not re.fullmatch(plain, str(path)):
        import ctypes
        short = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetShortPathNameW(str(path), short, len(short)):
            path = short.value
    return str(path) if re.fullmatch(plain, str(path)) else f'"{path}"'


def orchestra_command():
    """How a chat starts `orchestra`. On Windows without its .cmd file, because cmd.exe would take a message apart."""
    if not WINDOWS:
        return shlex.quote(str(ROOT / "orchestra"))
    return f"{bare(sys.executable)} {bare(ROOT / 'orchestra')}".replace("\\", "/")


def orchestra_home():
    return Path(os.environ.get("ORCHESTRA_HOME") or (Path.home() / ".orchestra")).expanduser()


def profile_path():
    return orchestra_home() / "agy-orchestra.json"


def chat_folder(host, chat):
    """Where a chat keeps the sessions of its agents and the user's message for a Chief on another tool."""
    if not re.fullmatch(r"[\w-]+", chat):
        raise ValueError("Sohbet kimliği geçersiz.")
    return orchestra_home() / "chats" / host / chat


def chief_rules():
    """How a Chief works. The Codex panel is built with the same file."""
    return (ROOT / "native/orchestra_chief_rules.md").read_text(encoding="utf-8").strip()


def media_rules():
    """What the Chief has to know about the listeners, or "" if the file cannot be read. A chat goes on without it."""
    try:
        return (ROOT / "native/orchestra_media_rules.md").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""


def agent_name(selection):
    effort = selection.get("effort")
    return f"{selection['provider']} {selection['model']}" + (f", efor {effort}" if effort else "")


def second_models(kind):
    """What `fallbacks.json` or `partners.json` holds, by tool and role. ValueError if the file is damaged."""
    try:
        data = json.loads((orchestra_home() / f"{kind}.json").read_text(encoding="utf-8"))
        valid = all(role not in NO_SECOND_MODEL[kind] and isinstance(selection["provider"], str)
                    and isinstance(selection["model"], str)
                    for roles in data.values() for role, selection in roles.items())
    except FileNotFoundError:
        return {}
    except (ValueError, LookupError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise ValueError(f"{kind}.json bozuk.")
    return data


def partners(host):
    """The partner models of a tool by role. A hook goes on without them when the file cannot be read."""
    try:
        return second_models("partners").get(host, {})
    except (OSError, ValueError):
        return {}


def roster(roles, partners=None):
    """The Chief's agents, one per line, and the rules for partners and listeners if there are any."""
    lines, paired = [], False
    for role, selection in roles.items():
        if role in ("chief", "chef"):
            continue
        line = f"- {role}: {agent_name(selection)}"
        other = (partners or {}).get(role)
        if other and (other["provider"], other["model"]) != (selection["provider"], selection["model"]):
            paired = True
            line += f" ve eşi {agent_name(other)} (salt okunur mesaja iki yanıt gelir, --write yalnız ilkine gider)"
        lines.append(line)
    if paired:
        lines.append(PARTNER_RULE)
    if any(role in roles for role in MEDIA_ROLES) and (rules := media_rules()):
        lines.append(rules)
    return "\n".join(lines) or "- (rol atanmadı, işi kendin yap)"


def selected_model():
    """The model that /model saved last, or None."""
    try:
        return read_settings()["model"] or None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def choice_when_activated():
    """What the profile keeps to notice a later choice of a model."""
    return {"model_when_activated": selected_model(), "activated_at": time.time_ns() // 1_000_000}


def typed_choice(history, since):
    """Has the user typed /model or /effort since then? Saving the same choice again changes nothing else to go by."""
    try:
        with open(history, "rb") as handle:
            handle.seek(max(0, os.fstat(handle.fileno()).st_size - 256 * 1024))
            lines = handle.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return False
    for line in reversed(lines):
        try:
            row = json.loads(line)
            if row["timestamp"] <= since:
                return False
            if re.match(r"/(model|effort)(\s|$)", row["display"].strip()):
                return True
        except (ValueError, LookupError, TypeError, AttributeError):
            continue
    return False


def read_settings():
    return json.loads((Path.home() / ".gemini/antigravity-cli/settings.json").read_text(encoding="utf-8"))


def chat_runs(chief):
    """Does this chat already run the Chief's model? The profile has its id, the settings have its label."""
    label = selected_model() or ""
    if "orchestrator" in chief["model"]:
        return label == f"Orchestrator ({'Neon' if chief['model'].endswith('-neon') else 'Carbon'})"
    if label.startswith("Orchestrator"):
        label = read_settings()["orchestrator"]["planner"]  # It leads, a second model carries out its plan.
    names = [re.findall(r"[a-z]+|\d+", name.lower()) for name in (f"{chief['model']} {chief.get('effort', '')}", label)]
    words, versions = zip(*(({part for part in name if part.isalpha()}, [part for part in name if part.isdigit()])
                            for name in names))
    # `gemini-4-neon-high` is shown as `Gemini Neon (High)`, without its version.
    return words[0] == words[1] and (versions[0] == versions[1] or not all(versions))


def replace(source, target):
    """Windows refuses this for the moment in which another program reads the file."""
    for _ in range(20 if WINDOWS else 0):
        try:
            return source.replace(target)
        except PermissionError:
            time.sleep(0.05)
    return source.replace(target)


def write_json(path, data):
    path = Path(os.path.realpath(path))  # A link, for example into a dotfiles folder, stays a link.
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            handle.close()
            replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def newest_message(transcript):
    """The user's message that the model has not seen yet, with the notes that Antigravity added below it.

    There is none when a turn goes on or when the end of a background command starts the model again.
    """
    for line in reversed(transcript.splitlines()):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("source") == "MODEL":
            break
        if row.get("type") == "USER_INPUT":
            return str(row.get("content"))
    return ""


def lead(roles, event, transcript, request):
    """Tell the chat once that it is the Chief, or have it pass every message on to the Chief's own session."""
    chief = roles.get("chief") or roles.get("chef")
    command = orchestra_command()
    here = not chief or (chief["provider"] == "antigravity" and chat_runs(chief))
    if here:
        text = CHIEF.format(agents=roster(roles, partners("antigravity")), rules=chief_rules(), command=command, outside=OUTSIDE, quotes=QUOTES)
    else:
        text = MESSENGER.format(chief=agent_name(chief), command=command, outside=OUTSIDE)
        folder = chat_folder("antigravity", event["conversationId"])
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (folder / "messages.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(request) + "\n")
    # The number changes with the roles, so a chat that knows older ones gets the text again.
    tag = f"{CHIEF_TAG} {hashlib.sha256(text.encode()).hexdigest()[:8]}"
    told = transcript.rfind(tag.encode())
    # Only the newest text counts: without a partner it can be the same again as one from before.
    newest = re.findall(re.escape(CHIEF_TAG.encode()) + rb" [0-9a-f]{8}", transcript)[-1:] == [tag.encode()]
    if newest and told > max(transcript.rfind(NOTE_TAG.encode()), len(transcript) - MEMORY):
        return None if here else f"{CHIEF_TAG} {NEXT_MESSAGE.format(command=command)}"
    return f"{tag} {text}"


def asks_to_open(request):
    """`orchestra` or `/orchestra` alone opens a paused Orchestra again."""
    return re.fullmatch(r"/?orchestra", request.strip(), re.I) is not None


def opened(host):
    return (f"Kullanıcı yalnız `orchestra` yazdı. Orchestra şu an açık, yeniden açıp açmamayı sorma. "
            f"`{orchestra_command()} roles show --host {host}` çalıştır (gerekirse sandbox dışında) ve rol tablosunu göster.")


def answer(event):
    if os.environ.get("ORCHESTRA_TASK") or event.get("rootConversationId") != event.get("conversationId"):
        return {}  # A task that Orchestra started, or a subagent: the user does not pick models there.
    path = profile_path()
    profile = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profile["roles"], dict) or not profile["roles"]:
        return {}
    transcript = Path(event["transcriptPath"]).read_bytes()
    request, _, notes = newest_message(transcript).rpartition("</USER_REQUEST>")
    request = request.removeprefix("<USER_REQUEST>").strip()
    note = NOTE
    if asks_to_open(request):
        write_json(path, {**profile, "active": True, "paused_by": None, **choice_when_activated()})
        note = None if request.startswith("/") else opened("antigravity")  # The skill of /orchestra shows the roles itself.
    elif profile["active"]:
        if "activated_at" not in profile:  # Saved by a version that did not keep it.
            profile = {**choice_when_activated(), **profile}
            write_json(path, profile)
        # The settings also show a choice made before the first message or during a turn.
        before, now = profile.get("model_when_activated"), selected_model()
        typed = typed_choice(Path.home() / ".gemini/antigravity-cli/history.jsonl", profile["activated_at"])
        if SWITCH.search(notes) or (before and now and before != now) or typed:
            write_json(path, {**profile, "active": False, "paused_by": "model"})
        elif not request or request.startswith("/orchestra"):
            return {}
        else:
            note = lead(profile["roles"], event, transcript, request)
    else:
        # A chat that got the roles still carries them from before the pause.
        roles = max(transcript.rfind(b"orchestra roles"), transcript.rfind(CHIEF_TAG.encode()))
        told = roles <= transcript.rfind(NOTE_TAG.encode()) or event["invocationNum"] > 0
        if profile["paused_by"] != "model" or told or "/orchestra" in request:
            return {}
    return {"injectSteps": [{"systemMessage": {"systemMessage": note}}]} if note else {}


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
        script = command.rpartition(" -S ")[2].strip('"') if WINDOWS else shlex.split(command)[-1]
        return Path(script).is_file()
    except (OSError, ValueError, LookupError, TypeError):
        return False


def install():
    # -I and -S keep modules in the current folder and site packages out, and start faster.
    script = Path(__file__).resolve()
    # Antigravity runs it in cmd.exe on Windows, where `python3` may only open the Microsoft Store.
    command = (f"{bare(sys.executable)} -I -S {bare(script)}" if WINDOWS
               else shlex.join(["python3", "-I", "-S", str(script)]))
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
        result = answer(json.loads(sys.stdin.buffer.read()))
    except Exception:
        result = {}
    print(json.dumps(result))  # Plain ASCII, whatever the code page is.
