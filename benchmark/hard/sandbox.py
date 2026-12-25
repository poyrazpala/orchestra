"""Run code that a model wrote: without network, other programs, the home folder, or writing outside its own folder."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile


SANDBOX_EXEC = "/usr/bin/sandbox-exec"
PROFILE = """(version 1)
(allow default)
(deny network*)
(deny process-fork)
(deny file-write*)
(allow file-write* (subpath "{work}") (literal "/dev/null"))
(deny file-read* (subpath "{home}"))
(allow file-read* (subpath "{work}") {python})
(allow file-read-metadata)
"""
# Beside every program in the sandbox. attempt() also ends endless loops.
TOOLS = '''import signal


class TooSlow(BaseException):
    pass


def _stop(*_):
    raise TooSlow()


signal.signal(signal.SIGALRM, _stop)


def attempt(function, seconds=10):
    """True if the function ends in time without an error."""
    signal.alarm(seconds)
    try:
        function()
        return True
    except BaseException:
        return False
    finally:
        signal.alarm(0)


def raises(kind, function):
    try:
        function()
    except kind:
        return
    raise AssertionError(f"no {kind.__name__}")
'''


def problem() -> str | None:
    """Why the answers cannot run here, or None if they can."""
    if not os.path.exists(SANDBOX_EXEC):
        return "The hard tasks need sandbox-exec, which only macOS has."
    if sys.version_info < (3, 12):
        return "The hard tasks need Python 3.12 or newer, because the models may use its library."
    return None


def run(files: dict[str, str], main: str, timeout: float = 90.0):
    """Run `main` beside `files` and return what it passes to report(). None if it broke or took too long."""
    if reason := problem():
        raise RuntimeError(reason)
    with tempfile.TemporaryDirectory(prefix="orchestra-hard-") as directory:
        work, mark = Path(directory).resolve(), secrets.token_hex(8)
        head = (
            f"import json, sys\nsys.path.insert(0, {str(work)!r})\n"
            f"def report(value):\n    print('\\n{mark}' + json.dumps(value), flush=True)\n"
        )
        for name, text in {**files, "sandbox_tools.py": TOOLS, "sandbox_main.py": head + main}.items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        home = Path.home().resolve()
        # A Python that is installed in the home folder still has to load its library.
        python = [path for path in {sys.base_prefix, sys.prefix} if Path(path).resolve().is_relative_to(home)]
        profile = PROFILE.format(work=work, home=home, python=" ".join(f'(subpath "{path}")' for path in python))
        process = subprocess.Popen(
            [SANDBOX_EXEC, "-p", profile, os.path.realpath(sys.executable), "-I", "-B", str(work / "sandbox_main.py")],
            cwd=work,
            env={"PATH": "/usr/bin:/bin", "TMPDIR": str(work)},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
        )
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            return None
        lines = [line.removeprefix(mark) for line in output.splitlines() if line.startswith(mark)]
        return json.loads(lines[-1]) if lines else None
