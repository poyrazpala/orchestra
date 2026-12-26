"""The second models that the user may give a role: a fallback for when the quota of the first one is
spent, and a partner that answers beside it. Both kinds are kept the same way.

A tool's error text only raises the question. Whether the quota is really spent is measured, because
a passing rate limit reads the same. A model found spent is noted, so that no chat tries it in vain.
"""
from contextlib import suppress
from datetime import datetime
import json
import re
import threading
import time

from core import usage
from core.providers import ProviderError
from hooks.agy_hook import orchestra_home, second_models, write_json


RETRY = 30 * 60  # For a spent model that does not say when its quota starts anew.
CHECK = 60  # How long a measured quota counts as spent before it is measured again, which takes seconds.
SPENT = 1  # Percent left at which a quota counts as spent.
QUOTA_ERROR = re.compile(r"(usage|session|weekly|hour|rate)[ _-]?limit|hit your [^.\n]{0,60}limit|quota"
                         r"|resource[ _]?exhausted|\b429\b", re.I)
# OpenCode has no quota to measure, so only words that say that it is used up count, not a passing rate limit.
SPENT_ERROR = re.compile(r"(usage|session|weekly|monthly|daily|hour|free)[ _-]?limit"
                         r"|hit your (?![^.\n]{0,60}rate)[^.\n]{0,60}limit|insufficient[ _]quota"
                         r"|quota[^.\n]{0,40}(exceeded|exhausted|reached)|(exceeded|out of)[^.\n]{0,40}quota", re.I)


FALLBACKS, PARTNERS = "fallbacks", "partners"
_WRITING = threading.RLock()  # Models and roles that work at the same time change the same files.


def path(kind=FALLBACKS):
    return orchestra_home() / f"{kind}.json"


def load(kind=FALLBACKS):
    """The second models by tool and role. A damaged file is an error, not an empty list."""
    try:
        return second_models(kind)
    except ValueError:
        name, those = ("Yedek", "yedekleri") if kind == FALLBACKS else ("Eş", "eşleri")
        raise ValueError(f"{name} model kaydı bozuk: {path(kind)}. Dosyayı düzelt veya silip {those} yeniden ata.") from None


def save(host, roles, kind=FALLBACKS):
    with _WRITING:
        data = {**load(kind), host: roles}
        write_json(path(kind), {tool: found for tool, found in data.items() if found})


def model_name(selection):
    """What a quota belongs to, without the effort."""
    return f"{selection['provider']} {selection['model']}"


def drop_same(host, role, selection, kind=FALLBACKS):
    """Remove a second model that has become the model of the role, and say whether there was one."""
    with _WRITING:
        found = load(kind).get(host, {})
        if role not in found or model_name(found[role]) != model_name(selection):
            return False
        del found[role]
        save(host, found, kind)
    return True


def state(selection, entry):
    """What is known about a spent quota, for a message."""
    renews = f"kotası {datetime.fromtimestamp(entry['resets']):%d.%m %H:%M} yenilenir" if entry["resets"] else \
        "kotasının yenilenme zamanı bilinmiyor"
    return f"{model_name(selection)} {renews}"


def _relevant(selection, rows):
    """The limits that count for this model."""
    model = selection["model"].lower()
    if selection["provider"] == "claude":  # "Opus, haftalık" holds for that model alone.
        return [row for row in rows if "," not in row["name"] or row["name"].split()[0].rstrip(",").lower() in model]
    if selection["provider"] == "antigravity":
        if not any(family in model for family in ("gemini", "claude", "gpt")):
            return []  # Nobody can tell which quota a model of another name uses.
        return [row for row in rows if row["name"].startswith("Gemini Models") == ("gemini" in model)]
    return rows


def measure(selection):
    """Whether the quota is spent now and when it starts anew. None if nobody can tell."""
    try:
        rows = _relevant(selection, usage.QUOTAS[selection["provider"]]())
        empty = [row for row in rows if row["left"] <= SPENT]
        if empty:
            resets = max((row["resets"] for row in empty if row["resets"]), default=None)
            return True, resets if resets and resets > time.time() else None
        # Values that were noted earlier can show that a quota is spent, but not that it is free again.
        return (False, None) if rows and not any(row.get("noted") for row in rows) else None
    except (OSError, RuntimeError, ValueError, LookupError, TypeError):  # OpenCode has no quota to ask for.
        return None


def _records():
    with suppress(OSError, ValueError):
        data = json.loads((orchestra_home() / "spent.json").read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return {}


def _note(selection, entry):
    with _WRITING:
        records = _records()
        if entry:
            records[model_name(selection)] = entry
        else:
            records.pop(model_name(selection), None)
        with suppress(OSError):  # The next message then finds it out again.
            write_json(orchestra_home() / "spent.json", records)


def spent(selection):
    """The note on a model whose quota is still spent, or None. Only a noted model is measured."""
    entry = _records().get(model_name(selection))
    try:
        if not entry["until"] > time.time():
            return None
        checked = entry.get("checked", 0)
        entry = {"until": entry["until"], "resets": entry["resets"]}
        if 0 <= time.time() - checked < CHECK:
            return entry
    except (LookupError, TypeError):
        return None
    found = measure(selection)
    if found and not found[0]:  # The user may have got a fresh quota.
        _note(selection, None)
        return None
    if found:
        if found[1]:
            entry = {"until": found[1], "resets": found[1]}
        _note(selection, {**entry, "checked": time.time()})
    return entry


def exhausted(selection, error):
    """Note and return that a failed message has found the quota spent. None for any other failure."""
    pattern = SPENT_ERROR if selection["provider"] == "opencode" else QUOTA_ERROR
    if not isinstance(error, ProviderError) or not pattern.search(error.own):
        return None
    if selection["provider"] == "opencode":
        resets = None
    else:
        found = measure(selection)
        if not found or not found[0]:
            return None
        resets = found[1]
    entry = {"until": resets or time.time() + RETRY, "resets": resets}
    _note(selection, {**entry, "checked": time.time()})
    return entry
