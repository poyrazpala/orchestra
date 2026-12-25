"""Isolation for every Python test. Each test module starts with `import tests`.

The programs under test edit the user's saved role settings and start `codex`,
`agy` and `opencode`, which spend quota and can change files. A forgotten patch
must not reach any of them. Importing this package first moves the settings to a
temporary home and puts stand-ins for the real tools on PATH, also for child
processes. An audit hook stops whatever still gets through in this process.
"""
import atexit
import ipaddress
import os
import pwd
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# HOME may already point to the temporary home of a parent test process.
REAL_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
LIVE_DIRS = (ROOT / ".orchestra", REAL_HOME / ".orchestra", REAL_HOME / ".codex", REAL_HOME / ".gemini",
             REAL_HOME / ".claude", REAL_HOME / ".config" / "opencode", REAL_HOME / ".local" / "share" / "opencode")
LIVE_TOOLS = ("codex", "agy", "opencode", "claude", "npm", "npx", "cargo", "rustup")
# A trailing separator keeps `.codex-old` from counting as `.codex`; a live folder can be a link.
_LIVE_PREFIXES = tuple({f"{path}{os.sep}" for live in LIVE_DIRS for path in (live, live.resolve())})
REMOTE_GIT = {"clone", "fetch", "pull", "push", "ls-remote"}
VIOLATIONS = []

if {"core", "hooks", "benchmark"} & set(sys.modules):
    raise RuntimeError("`import tests` must come before any Orchestra import.")

SANDBOX = Path(tempfile.mkdtemp(prefix="orchestra-tests-")).resolve()
HOME = SANDBOX / "home"
CHILD_VIOLATIONS = SANDBOX / "violations"
(SANDBOX / "bin").mkdir()
HOME.mkdir()
for _tool in LIVE_TOOLS:
    _stand_in = SANDBOX / "bin" / _tool
    _stand_in.write_text(f"#!/bin/sh\necho 'real {_tool} started from a test' >> '{CHILD_VIOLATIONS}'\n"
                         f"echo 'tests: {_tool} is blocked' >&2\nexit 97\n")
    _stand_in.chmod(0o755)
os.environ.update({
    "HOME": str(HOME), "ORCHESTRA_HOME": str(HOME / ".orchestra"), "CODEX_HOME": str(HOME / ".codex"),
    "PATH": f"{SANDBOX / 'bin'}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
    "PYTHONDONTWRITEBYTECODE": "1",
})
# The tests may themselves run inside a chat of one of the tools.
for _name in ("CODEX_THREAD_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT",
              "CLAUDE_CONFIG_DIR", "CODEX_SANDBOX", "ORCHESTRA_TASK"):
    os.environ.pop(_name, None)
sys.dont_write_bytecode = True
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class IsolationError(RuntimeError):
    """A test reached for the user's settings or programs, a real tool or the internet."""


def _refuse(message):
    VIOLATIONS.append(message)
    raise IsolationError(message)


def _is_live(path, folder=None):
    if not isinstance(path, (str, bytes, os.PathLike)) or folder not in (None, -1):
        return False  # An open file or folder was checked when it was opened.
    return f"{os.path.realpath(os.fsdecode(path))}{os.sep}".startswith(_LIVE_PREFIXES)


def _is_real_tool(program, environment):
    search = (environment or os.environ).get("PATH")
    path = shutil.which(os.fsdecode(program), path=search) or os.fsdecode(program)
    if Path(path).name not in LIVE_TOOLS:
        return False
    # Fakes written by a test live in a temporary folder.
    temporary = Path(tempfile.gettempdir()).resolve()
    return temporary not in Path(path).resolve().parents


def _is_foreign(pid):
    """Is this a running program from outside this terminal session? Fake processes have made-up ids."""
    try:
        return os.getsid(pid) != os.getsid(0)
    except OSError:
        return False  # Nothing runs under this id.


def _is_remote(address):
    if not isinstance(address, tuple):
        return False  # Unix sockets stay on this machine.
    try:
        return not ipaddress.ip_address(address[0]).is_loopback
    except ValueError:
        return address[0] != "localhost"


# Audit event -> positions of each path and of the open folder it is relative to.
_PATH_EVENTS = {
    "os.mkdir": [(0, 2)], "os.remove": [(0, 1)], "os.rmdir": [(0, 1)], "shutil.rmtree": [(0, 1)],
    "os.chmod": [(0, 2)], "os.truncate": [(0, None)], "os.symlink": [(1, 2)],
    "os.rename": [(0, 2), (1, 3)], "os.link": [(0, 2), (1, 3)],
}


def _guard(event, args):
    if event == "open":
        path, mode, flags = args
        # os.open() does not say which open folder a relative path belongs to; rmtree uses that to read.
        unknown_folder = mode is None and not flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT) \
            and isinstance(path, (str, bytes)) and not os.path.isabs(path)
        if not unknown_folder and _is_live(path):
            _refuse(f"live file used: {os.fsdecode(path)}")
    elif event in _PATH_EVENTS:
        for path, folder in _PATH_EVENTS[event]:
            if _is_live(args[path], None if folder is None else args[folder]):
                _refuse(f"live file used: {os.fsdecode(args[path])}")
    elif event in ("subprocess.Popen", "os.exec", "os.posix_spawn"):
        command = args[1] if isinstance(args[1], (list, tuple)) else [args[1]]
        if _is_real_tool(args[0], args[-1]):
            _refuse(f"real tool started: {os.fsdecode(args[0])}")
        if Path(os.fsdecode(args[0])).name == "git" and REMOTE_GIT & {str(part) for part in command}:
            _refuse("git used the network")
    elif event in ("os.kill", "os.killpg") and args[1] and _is_foreign(args[0]):
        _refuse(f"signal to a program that the tests did not start: {args[0]}")
    elif event == "socket.connect" and _is_remote(args[1]):
        _refuse(f"internet connection: {args[1][0]}")
    elif event == "socket.getaddrinfo" and args[0] not in (None, "localhost", "127.0.0.1", "::1"):
        _refuse(f"internet lookup: {args[0]}")


sys.addaudithook(_guard)


@atexit.register
def _report():
    """Product code may swallow the exception; the run must fail all the same."""
    found = set(VIOLATIONS)
    if CHILD_VIOLATIONS.exists():
        found |= set(CHILD_VIOLATIONS.read_text().splitlines())
    shutil.rmtree(SANDBOX, ignore_errors=True)
    if found:
        print("\nISOLATION FAILED\n" + "\n".join(sorted(found)), file=sys.stderr, flush=True)
        sys.stdout.flush()
        os._exit(3)
