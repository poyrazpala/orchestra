"""Isolation for every Python test. Each test module starts with `import tests`.

The programs under test edit the user's saved role settings and start `codex`,
`agy` and `opencode`, which spend quota and can change files. A forgotten patch
must not reach any of them. Importing this package first moves the settings to a
temporary home and puts stand-ins for the real tools on PATH, also for child
processes. An audit hook stops whatever still gets through in this process.
"""
import atexit
import functools
import io
import ipaddress
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

try:
    import pwd
except ImportError:  # Windows
    pwd = None

ROOT = Path(__file__).resolve().parents[1]
# HOME may already point to the temporary home of a parent test process.
REAL_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir if pwd else os.environ.get("TESTS_REAL_HOME") or Path.home()).resolve()
WINDOWS = os.name == "nt"
LIVE_DIRS = (ROOT / ".orchestra", REAL_HOME / ".orchestra", REAL_HOME / ".codex", REAL_HOME / ".gemini",
             REAL_HOME / ".claude", REAL_HOME / ".config" / "opencode", REAL_HOME / ".local" / "share" / "opencode")
LIVE_TOOLS = ("codex", "agy", "opencode", "claude", "npm", "npx", "cargo", "rustup")
# A trailing separator keeps `.codex-old` from counting as `.codex`; a live folder can be a link.
_LIVE_PREFIXES = tuple({os.path.normcase(f"{path}{os.sep}") for live in LIVE_DIRS for path in (live, live.resolve())})
REMOTE_GIT = {"clone", "fetch", "pull", "push", "ls-remote"}
VIOLATIONS = []

if {"core", "hooks", "benchmark"} & set(sys.modules):
    raise RuntimeError("`import tests` must come before any Orchestra import.")

SANDBOX = Path(tempfile.mkdtemp(prefix="orchestra-tests-")).resolve()
HOME = SANDBOX / "home"
CHILD_VIOLATIONS = SANDBOX / "violations"
(SANDBOX / "bin").mkdir()
HOME.mkdir()
(SANDBOX / "file").touch()
UNWRITABLE = str(SANDBOX / "file" / "x")  # Nobody can make a folder inside a file.


@functools.cache
def _windows_launcher():
    """The small program from pip that starts the Python code behind it. Windows starts only an .exe by its name."""
    from pip._vendor import distlib
    return (Path(distlib.__file__).parent / "t64.exe").read_bytes()


def program(path, source):
    """Write a program in Python that can be started by its name, and return its path."""
    if not WINDOWS:
        path.write_text(f"#!{sys.executable}\n{source}", encoding="utf-8")
        path.chmod(0o755)
        return path
    path = path.with_name(f"{path.name}.exe")
    code = io.BytesIO()
    with zipfile.ZipFile(code, "w") as archive:
        archive.writestr("__main__.py", source)
    # The real tools read and write UTF-8, whatever the code page is.
    path.write_bytes(_windows_launcher() + f'#!"{sys.executable}" -X utf8\r\n'.encode() + code.getvalue())
    return path


# Claude Code as far as `orchestra roles` needs it: it greets with its models and answers no prompt.
CLAUDE = '''import json, sys
assert "stream-json" in sys.argv and json.loads(sys.stdin.read())["request"] == {"subtype": "initialize"}
print(json.dumps({"type": "control_response", "response": {"response": {"models": [{"value": "opus", "displayName": "Opus 5.6"}]}}}))
'''


def home(folder):
    """The variables that make a folder the home of a program."""
    return {"HOME": str(folder), "USERPROFILE": str(folder)}


def is_running(pid):
    if WINDOWS:
        listing = subprocess.run(["tasklist", "/NH", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
        return str(pid) in listing.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


for _tool in LIVE_TOOLS:
    program(SANDBOX / "bin" / _tool, f"""import sys
with open({str(CHILD_VIOLATIONS)!r}, "a") as log:
    print("real {_tool} started from a test", file=log)
sys.exit("tests: {_tool} is blocked")
""")
os.environ.update({
    **home(HOME), "TESTS_REAL_HOME": str(REAL_HOME), "ORCHESTRA_HOME": str(HOME / ".orchestra"), "CODEX_HOME": str(HOME / ".codex"),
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
    return os.path.normcase(f"{os.path.realpath(os.fsdecode(path))}{os.sep}").startswith(_LIVE_PREFIXES)


def _is_real_tool(name, environment):
    search = (environment or os.environ).get("PATH")
    path = shutil.which(os.fsdecode(name), path=search) or os.fsdecode(name)
    if Path(path).stem not in LIVE_TOOLS:
        return False
    # Fakes written by a test live in a temporary folder.
    temporary = Path(tempfile.gettempdir()).resolve()
    return temporary not in Path(path).resolve().parents


def _is_foreign(pid, number):
    """Is this a running program from outside this terminal session? Fake processes have made-up ids."""
    if WINDOWS:
        return number != signal.CTRL_BREAK_EVENT  # That reaches only programs in the same console.
    if abs(pid) == 1:  # -1 means every program.
        return True
    try:
        return os.getsid(abs(pid)) != os.getsid(0)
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
            # Python 3.10 does not name the folder of shutil.rmtree.
            if _is_live(args[path], args[folder] if folder is not None and folder < len(args) else None):
                _refuse(f"live file used: {os.fsdecode(args[path])}")
    elif event in ("subprocess.Popen", "os.exec", "os.posix_spawn"):
        # Windows passes one line on, and the name of the program is its first word.
        command = args[1] if isinstance(args[1], (list, tuple)) else args[1].split()
        started = args[0] or re.match(r'"([^"]*)"|(\S*)', args[1]).expand(r"\1\2")
        if _is_real_tool(started, args[-1]):
            _refuse(f"real tool started: {os.fsdecode(started)}")
        if Path(os.fsdecode(started)).stem == "git" and REMOTE_GIT & {str(part) for part in command}:
            _refuse("git used the network")
    elif event in ("os.kill", "os.killpg") and args[1] and _is_foreign(*args[:2]):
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
    _PATH_EVENTS.clear()  # A link to a live folder may be left in the sandbox. Only the link goes.
    shutil.rmtree(SANDBOX, ignore_errors=True)
    if found:
        print("\nISOLATION FAILED\n" + "\n".join(sorted(found)), file=sys.stderr, flush=True)
        sys.stdout.flush()
        os._exit(3)
