"""What the agents are doing right now, for `orchestra watch`.

Every message that an agent works on has a file of its own, which stays locked as long as the work
goes on. A file that can be locked was left by a program that has died. The tools' events also tell
how much text a session has grown to.
"""
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import uuid

from core import system, usage
from core.providers import _amount
from hooks.agy_hook import agent_name, orchestra_home


QUIET = 120  # Seconds without an event after which `watch` says so. Nothing is stopped.
RECENT = 60 * 60
RECENT_SHOWN = 3
# What a tool call does, by the name that the tools give it, and the argument that tells on what.
VERBS = {
    "okuyor": (("read", "read_file"), ("file_path", "path", "Path")),
    "arıyor": (("grep", "glob"), ("pattern",)),
    "yazıyor": (("edit", "write", "write_file", "notebookedit"), ("file_path", "notebook_path", "path", "Path")),
    "komut": (("bash", "shell", "run_command"), ("command", "CommandLine")),
    "webde": (("websearch", "webfetch"), ("query", "url")),
}
THINKING, ANSWERING = "düşünüyor", "yanıtını yazıyor"


def folder():
    return orchestra_home() / "live"


def _dict(value):
    return value if isinstance(value, dict) else {}


def _shown_path(path, workspace):
    """A file inside the workspace without the folders that lead to it."""
    if os.path.isabs(path):
        for candidate in (path, os.path.realpath(path)):
            with suppress(ValueError):
                return Path(candidate).relative_to(workspace).as_posix()
    return path


def _tool(name, arguments, workspace):
    if not isinstance(name, str):
        return None
    for verb, (names, keys) in VERBS.items():
        if name.lower() in names:
            for key in keys:
                value = _dict(arguments).get(key)
                if isinstance(value, str) and value:
                    return f"{verb}: {_shown_path(value, workspace) if verb in ('okuyor', 'yazıyor') else value}"
    return name


def _codex_item(item, workspace):
    kind = item.get("type")
    if kind == "command_execution":
        shell = re.fullmatch(r"\S*sh -l?c (['\"])(.*)\1", str(item.get("command")), re.S)  # Codex names its shell too.
        return _tool("shell", {"command": shell[2]} if shell else item, workspace)
    if kind == "file_change":
        changes = item.get("changes")
        return _tool("edit", changes[0], workspace) if isinstance(changes, list) and changes else None
    if kind == "mcp_tool_call":
        return ".".join(str(item[key]) for key in ("server", "tool") if item.get(key)) or None
    if kind == "web_search":
        return _tool("websearch", item, workspace)
    return {"reasoning": THINKING, "agent_message": ANSWERING}.get(str(kind))


def action(event, workspace):
    """What an event of any of the four tools says that the agent is doing, or None."""
    kind = event.get("type")
    if kind == "assistant":  # Claude Code
        content = _dict(event.get("message")).get("content")
        found = None
        for block in map(_dict, content if isinstance(content, list) else ()):
            if block.get("type") == "tool_use":
                found = _tool(block.get("name"), block.get("input"), workspace) or found
            else:
                found = {"thinking": THINKING, "text": ANSWERING}.get(str(block.get("type")), found)
        return found
    if event.get("event") == "step_update":  # Antigravity
        step = _dict(event.get("step_update"))
        if step.get("step_type") == "tool":
            return _tool(step.get("tool_name"), _dict(step.get("tool_info")).get("parameters"), workspace)
        return ANSWERING if step.get("step_type") == "agent_response" and step.get("text_delta") else None
    if kind == "tool_use":  # OpenCode
        part = _dict(event.get("part"))
        return _tool(part.get("tool"), _dict(part.get("state")).get("input"), workspace)
    if kind == "text":
        return ANSWERING
    if kind in ("item.started", "item.completed"):  # Codex
        return _codex_item(_dict(event.get("item")), workspace)
    return None


def context(event):
    """How many tokens the step behind this event has read. None if it does not tell; Codex never does."""
    used, names = {}, ()
    if event.get("type") == "assistant" and not event.get("parent_tool_use_id"):  # Not a subagent of Claude Code.
        used = _dict(_dict(event.get("message")).get("usage"))
        names = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    elif event.get("event") == "step_update":
        step = _dict(event.get("step_update"))
        if step.get("step_type") == "agent_response":
            used, names = step.get("usage"), ("input_tokens", "cache_read_tokens")
    elif event.get("type") == "step_finish":
        tokens = _dict(_dict(event.get("part")).get("tokens"))
        cache = _dict(tokens.get("cache"))
        used, names = {**cache, "input": tokens.get("input")}, ("input", "read", "write")
    return sum(_amount(used, name) for name in names) or None


class Status:
    """One agent at work. `seen` takes its events; the file is rewritten at most once a second."""

    def __init__(self, workspace, **facts):
        self.workspace = workspace
        self.state = {**facts, "workspace": str(workspace), "started": time.time(), "heard": time.time(),
                      "action": "", "context": None}
        self.handle = None
        self.written = 0.0

    def start(self):
        folder().mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder() / f"{uuid.uuid4().hex}.json"
        while True:
            handle = open(path, "x", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600))
            system.lock(handle)
            if os.fstat(handle.fileno()).st_nlink:
                break
            handle.close()  # `watch` took it for a dead one before it was locked.
        self.handle = handle
        self.write()

    def write(self):
        if self.handle:
            with suppress(OSError):  # The work goes on without being watched.
                self.handle.seek(0)
                self.handle.truncate()
                self.handle.write(json.dumps(self.state))
                self.handle.flush()
                self.written = time.monotonic()

    def seen(self, event):
        self.state["heard"] = time.time()
        self.state["context"] = context(event) or self.state["context"]
        found = (action(event, self.workspace) or "")[:500]
        changed = found and found != self.state["action"]
        if changed:
            self.state["action"] = found
        if changed or time.monotonic() - self.written >= 1:
            self.write()

    def close(self):
        handle, self.handle = self.handle, None
        if handle:
            with suppress(OSError):
                handle.close()
                Path(handle.name).unlink(missing_ok=True)


@contextmanager
def status(workspace, **facts):
    current = Status(workspace, **facts)
    try:
        with suppress(OSError):
            current.start()
        yield current
    finally:
        current.close()


def running():
    """The agents at work, the longest first. Files of programs that have died are removed."""
    found = []
    for path in folder().glob("*.json"):
        dead = False
        with suppress(OSError, ValueError):  # Gone meanwhile, or half written.
            with path.open(encoding="utf-8") as handle:
                try:
                    system.lock(handle, wait=False)
                except BlockingIOError:
                    state = json.loads(handle.read())
                    if isinstance(state, dict):
                        found.append(state)
                else:
                    dead = True
                    if not system.WINDOWS:
                        path.unlink()
            if dead and system.WINDOWS:  # It does not delete an open file.
                path.unlink()
    return sorted(found, key=lambda state: str(state.get("started")))


def _clean(text):
    """Text from a model or a file must not move the cursor or start a line."""
    return "".join(char if char.isprintable() else " " for char in str(text))


def _duration(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f"{minutes} dk {seconds} sn" if minutes else f"{seconds} sn"


def view():
    """The screen of `orchestra watch`."""
    now, rows = time.time(), []
    for state in running():
        with suppress(LookupError, TypeError, ValueError, AttributeError):
            quiet = now - state["heard"]
            rows.append((_clean(state["role"]), _duration(now - state["started"]), _clean(agent_name(state["selection"])),
                         _clean(state["action"] or "başlıyor")
                         + (f"  ({int(quiet // 60)} dk'dır ses yok)" if quiet >= QUIET else "")))
    lines = [f"Orchestra · {len(rows)} ajan çalışıyor", ""] if rows else ["Çalışan ajan yok."]
    widths = [max((len(row[column]) for row in rows), default=0) for column in range(3)]
    lines += [f"{role:{widths[0]}}  {spent:>{widths[1]}}  {agent:{widths[2]}}  {doing}" for role, spent, agent, doing in rows]
    finished = []
    for entry in reversed(usage.recent(RECENT)):
        with suppress(LookupError, TypeError, ValueError):
            failed = "" if entry["done"] else "  hatalı"
            ago = int(now - entry["time"])
            finished.append(f"{_clean(entry['role']):10} {f'{ago // 60} dk' if ago >= 60 else f'{max(0, ago)} sn'} önce  "
                            f"{_clean(entry['provider'])} {_clean(entry['model'])}  {int(entry['seconds'])} sn{failed}")
        if len(finished) == RECENT_SHOWN:
            break
    if finished:
        lines += ["", "Son bitenler", *finished]
    width = shutil.get_terminal_size((120, 24)).columns
    return "\n".join(line[:width] for line in lines)


def watch(once=False):
    """Show the agents at work, anew every second until Ctrl-C. Once where nothing can be redrawn."""
    if once or not sys.stdout.isatty():
        print(view())
        return 0
    system.enable_ansi()
    try:
        while True:
            print(f"\x1b[H\x1b[2J{view()}", flush=True)
            time.sleep(1)
    except KeyboardInterrupt:
        return 0
