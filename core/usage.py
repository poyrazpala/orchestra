"""What the agents have used and how much quota is left. Nothing here calls a model.

Every message to an agent adds one line to usage.jsonl: when, which role and model, how long and how
many tokens. The messages and the answers themselves are not written there.
"""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import suppress
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from zoneinfo import ZoneInfo

from core import system
from core.providers import CATALOG_TIMEOUT, _executable, _invoke, _json_events, cancel
from hooks.agy_hook import orchestra_home


TOKENS = ("input", "cached", "output")
SESSIONS_READ = 5
TAIL = 256 * 1024
CODEX_ANSWER_TIMEOUT = 10  # Usually it takes less than a second, and the noted limits are there if it does not come.
WINDOWS = {300: "5 saatlik", 10080: "haftalık"}
CLAUDE_LIMIT = re.compile(r"Current (session|week)(?: \((.+?)\))?: (\d+)% used(?:.* resets (.+?) \((.+)\))?")
AGY_LIMITS = {"weekly limit remaining": "haftalık", "five hour limit remaining": "5 saatlik"}


def ledger():
    return orchestra_home() / "usage.jsonl"


def record(host, role, selection, seconds, tokens, done):
    """Add one message. An answer must not get lost because this file cannot be written."""
    entry = {"time": round(time.time()), "chat": host, "role": role, "provider": selection["provider"],
             "model": selection["model"], "seconds": round(seconds), "done": done, **(tokens or {})}
    with suppress(OSError):
        ledger().parent.mkdir(parents=True, exist_ok=True)
        with open(ledger(), "a", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600)) as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _tail(path):
    """The JSON lines at the end of a file."""
    with path.open("rb") as handle:
        handle.seek(max(0, path.stat().st_size - TAIL))
        return _json_events(handle.read().decode("utf-8", "replace"))


def recent(seconds):
    """The messages that have ended in the last seconds, oldest first."""
    try:
        entries = _tail(ledger())
    except OSError:
        return []
    return [entry for entry in entries
            if isinstance(entry.get("time"), (int, float)) and entry["time"] >= time.time() - seconds]


def summary(days):
    """The messages of the last days added up per role and model, the largest use first."""
    try:
        lines = ledger().read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    rows = {}
    for entry in _json_events(lines):
        with suppress(LookupError, TypeError):
            if entry["time"] < time.time() - days * 24 * 60 * 60:
                continue
            key = entry["role"], entry["provider"], entry["model"]
            row = rows.setdefault(key, {**dict(zip(("role", "provider", "model"), key)), "messages": 0, "failed": 0,
                                        "uncounted": 0, "seconds": 0, **dict.fromkeys(TOKENS, 0)})
            row["messages"] += 1
            row["failed"] += not entry["done"]
            row["uncounted"] += "input" not in entry
            for name in ("seconds", *TOKENS):
                row[name] += entry.get(name, 0)
    return sorted(rows.values(), key=lambda row: row["input"] + row["output"], reverse=True)


def _codex_limits():
    """The limits as they are now. The app server of Codex tells them without a model."""
    questions = ({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "orchestra", "version": "1"}}},
                 {"method": "initialized"}, {"id": 2, "method": "account/rateLimits/read"})
    with system.Program([_executable("codex"), "app-server"], env={**os.environ, "ORCHESTRA_TASK": "1"},
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        encoding="utf-8", errors="replace") as server:
        watch = threading.Timer(CODEX_ANSWER_TIMEOUT, server.stop)
        watch.start()
        try:
            # The server ends together with its input, so the input stays open until the answer is there.
            server.stdin.write("".join(json.dumps(question) + "\n" for question in questions))
            server.stdin.flush()
            for line in server.stdout:
                for event in _json_events(line):
                    if event.get("id") == 2:
                        limits = event["result"]["rateLimits"]
                        return [(limit["windowDurationMins"], limit["usedPercent"], limit["resetsAt"])
                                for limit in (limits.get("primary"), limits.get("secondary")) if limit]
        finally:
            watch.cancel()
            server.stop()
    raise RuntimeError("codex kota bilgisi vermedi.")


def _codex_sessions():
    return Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")) / "sessions"


def _token_counts(path):
    """The events near the end of a Codex session record that count tokens, with their contents."""
    for event in _tail(path):
        payload = event.get("payload")
        if isinstance(payload, dict) and payload.get("type") == "token_count":
            yield event, payload


def codex_context(session):
    """How many tokens the last step of a Codex session has read, or None. Its stream does not tell."""
    found = None
    with suppress(OSError):
        for path in sorted(_codex_sessions().rglob(f"*-{session}.jsonl"), key=lambda path: path.stat().st_mtime)[-1:]:
            for _, payload in _token_counts(path):
                with suppress(LookupError, TypeError):
                    used = payload["info"]["last_token_usage"]["input_tokens"]  # The cached part is in it.
                    found = used if type(used) is int and used > 0 else found
    return found


def _noted_codex_limits():
    """The limits that Codex wrote down after its last answer on this computer, and when that was."""
    folder = _codex_sessions()
    newest = sorted(folder.rglob("*.jsonl"), key=lambda path: path.stat().st_mtime)[-SESSIONS_READ:]
    found = []
    for path in newest:
        found += [(event["timestamp"], payload["rate_limits"])
                  for event, payload in _token_counts(path) if payload.get("rate_limits")]
    if not found:
        return [], None
    when, limits = max(found, key=lambda item: item[0])
    return ([(limit["window_minutes"], limit["used_percent"], limit["resets_at"])
             for limit in (limits.get("primary"), limits.get("secondary")) if limit],
            datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp())


def codex_quota():
    try:
        limits, noted = _codex_limits(), None
    except (OSError, RuntimeError, LookupError, TypeError):  # Such as an older Codex, or no connection.
        limits, noted = _noted_codex_limits()
    rows = []
    for minutes, used, resets in limits:
        over = resets is not None and resets <= time.time()  # The window has ended since then and a new one is unused.
        rows.append({"provider": "codex", "name": WINDOWS.get(minutes, f"{minutes} dakikalık"),
                     "left": 100 if over else round(100 - used), "resets": None if over else resets, "noted": noted})
    return rows


def antigravity_quota():
    result = _invoke([_executable("antigravity"), "usage"], timeout=CATALOG_TIMEOUT)
    rows = []
    for line in result.stdout.splitlines():
        models, limit, left, resets = [*re.split(r"\t| {2,}", line.strip()), "", "", "", ""][:4]
        if re.fullmatch(r"\d+%", left):
            when = datetime.fromisoformat(resets.replace("Z", "+00:00")).timestamp() if resets else None
            rows.append({"provider": "antigravity", "name": f"{models}, {AGY_LIMITS.get(limit.lower(), limit)}",
                         "left": int(left[:-1]), "resets": when})
    if not rows:
        raise RuntimeError("agy usage kota bilgisi vermedi.")
    return rows


def _claude_reset(text, zone):
    """When a limit starts anew, from a text such as `Dec 31 at 7pm`. None if it has another form."""
    try:
        zone = ZoneInfo(zone)
    except (ValueError, LookupError, OSError):
        zone = None  # Windows has no list of zones. Claude names the one of this computer.
    with suppress(ValueError):
        now = datetime.now(zone)
        day, _, clock = text.partition(" at ")
        when = datetime.strptime(f"{now.year} {day} {clock}", f"%Y %b %d %I{':%M' if ':' in clock else ''}%p").replace(tzinfo=now.tzinfo)
        # The text has no year. A day in early January that is named in December belongs to the next one.
        return (when if when > now - timedelta(days=30) else when.replace(year=now.year + 1)).timestamp()
    return None


def claude_quota():
    """The limits of a Claude plan. An API key has none. The command answers without a model."""
    result = _invoke([_executable("claude"), "-p", "--restricted", "--strict-mcp-config", "--no-session-persistence",
                      "/usage"], timeout=CATALOG_TIMEOUT)
    rows = []
    for window, models, used, resets, zone in CLAUDE_LIMIT.findall(result.stdout):
        name = "5 saatlik" if window == "session" else "haftalık"
        rows.append({"provider": "claude", "name": name if models in ("", "all models") else f"{models}, {name}",
                     "left": 100 - int(used), "resets": _claude_reset(resets, zone) if resets else None})
    if not rows:
        raise RuntimeError("claude /usage kota bilgisi vermedi.")
    return rows


QUOTAS = {"codex": codex_quota, "antigravity": antigravity_quota, "claude": claude_quota}


def quota_line(row):
    until = f", {datetime.fromtimestamp(row['resets']):%d.%m %H:%M} yenilenir" if row["resets"] else ""
    # An old value can be far off, for example after the user has got a fresh quota.
    noted = f" ({datetime.fromtimestamp(row['noted']):%d.%m %H:%M} değeri, güncel olmayabilir)" if row.get("noted") else ""
    return f"{row['provider']} {row['name']} kota: %{row['left']} kaldı{until}{noted}"


def _count(number):
    return f"{number:,}".replace(",", ".")


def report(days):
    """The summary and the quotas as text for the terminal and the chat."""
    rows = summary(days)
    lines = [f"Son {days} günde rollerin harcaması", ""]
    if rows:
        lines += ["| Rol | Model | Mesaj | Yeni girdi | Önbellekten | Çıktı | Süre |", "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
        for row in rows:
            failed = f" ({row['failed']} hatalı)" if row["failed"] else ""
            lines.append(f"| `{row['role']}` | {row['provider']} `{row['model']}` | {row['messages']}{failed} | "
                         + " | ".join(_count(row[name]) for name in TOKENS) + f" | {row['seconds'] // 60} dk {row['seconds'] % 60} sn |")
        if uncounted := sum(row["uncounted"] for row in rows):
            lines += ["", f"{uncounted} mesajın token sayısı bilinmiyor ve toplama girmedi."]
    else:
        lines.append("Kayıt yok.")
    lines += ["", "Açık sohbetin kendisi ve Codex'in kendi alt ajanları bu tabloda yoktur.", ""]

    def quotas(provider):
        try:
            return [quota_line(row) for row in QUOTAS[provider]()] or [f"{provider} kota: bilgi yok"]
        except (OSError, RuntimeError, ValueError, LookupError, TypeError) as error:
            return [f"{provider} kota: okunamadı ({error})"]

    with ThreadPoolExecutor(max(1, len(QUOTAS))) as pool:  # Each tool takes seconds to tell.
        try:
            running = [pool.submit(quotas, provider) for provider in QUOTAS]
            while wait(running, timeout=0.5).not_done:  # Windows delivers Ctrl-C only between two waits.
                pass
        except BaseException:
            cancel()  # The pool waits for the tools.
            raise
        lines += [line for future in running for line in future.result()]
    return "\n".join(lines)
