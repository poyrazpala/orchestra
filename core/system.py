"""What Windows does differently: starting and stopping programs, locks, and files that are in use."""
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time


WINDOWS = os.name == "nt"
if WINDOWS:
    import _thread
    import ctypes
    import msvcrt
    if sys.version_info < (3, 12, 4):  # Older ones let every user of the computer read a temporary folder.
        raise SystemExit("Orchestra, Windows'ta Python 3.12.4 veya daha yenisini ister.")
else:
    import fcntl

EXE = ".exe" if WINDOWS else ""
# Outside the home folder, and a temporary folder in it is private.
SHARED_FOLDER = os.environ.get("ProgramData", r"C:\ProgramData") if WINDOWS else "/tmp"
STOP_GRACE = 2
# Flags for os.open() that refuse a link and do not wait for the other end of a pipe.
PLAIN_FILE = 0 if WINDOWS else os.O_NOFOLLOW | os.O_NONBLOCK
# Options for a program that goes on after this one, without a window.
BACKGROUND = {"creationflags": 0x08000000 | 0x00000200} if WINDOWS else {"start_new_session": True}
_LOCKED_BYTE = 0x7FFF0000  # Windows locks a part of a file for reading too, so it is one far behind the content.
_COMMAND_LIMIT = 32_766
_SHIM_TARGET = re.compile(r'"%(?:~dp0|dp0%)\\?([^"%]+)"\s+%\*')


def prepare():
    """Set up a program that a user or a chat starts."""
    # Closing the terminal and a plain `kill` must stop the agents too. nohup asks to ignore the former.
    for name in {"SIGTERM", "SIGHUP", "SIGBREAK"} & set(signal.Signals.__members__):
        if signal.getsignal(signal.Signals[name]) != signal.SIG_IGN:
            signal.signal(signal.Signals[name], signal.default_int_handler)
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # Windows would use the code page of the country in a pipe.


def enable_ansi():
    """Let the Windows console follow the codes that clear the screen. Newer terminals do anyway."""
    if WINDOWS:
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetStdHandle.restype = ctypes.c_void_p
        kernel.SetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        # Processed output, wrapping and virtual terminal processing.
        kernel.SetConsoleMode(kernel.GetStdHandle(-11), 7)


def lock(file, wait=True):
    """Lock an open file until it is closed. Without `wait` a file in use raises BlockingIOError."""
    number = file if isinstance(file, int) else file.fileno()
    if not WINDOWS:
        return fcntl.flock(number, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    position = os.lseek(number, 0, os.SEEK_CUR)
    try:
        while True:
            os.lseek(number, _LOCKED_BYTE, os.SEEK_SET)
            try:
                return msvcrt.locking(number, msvcrt.LK_NBLCK, 1)
            except PermissionError:
                if not wait:
                    raise BlockingIOError("Dosya kullanımda.") from None
                time.sleep(0.2)
    finally:
        os.lseek(number, position, os.SEEK_SET)


def replace_program(source, target):
    """Put a new program in the place of one that may be running. Windows only lets a running one be renamed."""
    if not WINDOWS or not target.exists():
        source.replace(target)
        return
    old = target.with_name(f"{target.name}.{time.time_ns()}.old")
    target.rename(old)
    try:
        source.replace(target)
    except OSError:
        old.rename(target)
        raise
    for left in target.parent.glob(f"{target.name}.*.old"):
        try:
            left.unlink()
        except OSError:
            pass  # Still running. A later installation deletes it.


def delete_folder(folder):
    if WINDOWS:  # Git marks its files read-only, and Windows does not delete such a file.
        for path in folder.glob(".git/objects/**/*"):
            path.chmod(0o600)
    shutil.rmtree(folder, ignore_errors=True)


def become(program, args):
    """Go on as another program. Windows cannot do that, so this one waits for it and passes its result on."""
    command = [str(program), *args]
    if not WINDOWS:
        os.execv(program, command)
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C belongs to the program.
    # The panel needs Python to name a command that a chat can run.
    return subprocess.Popen(command, env={**os.environ, "ORCHESTRA_PYTHON": sys.executable}).wait()


def interrupt():
    """Send SIGTERM to the main thread of this program from another thread."""
    if WINDOWS:
        _thread.interrupt_main(signal.SIGTERM)
    else:
        signal.pthread_kill(threading.main_thread().ident, signal.SIGTERM)


def real_command(program):
    """What a command file of npm starts. cmd.exe would take a prompt apart at its quotes and line breaks."""
    program = Path(program)
    if program.suffix.lower() not in (".cmd", ".bat"):
        return [str(program)]
    text = program.read_text(encoding="utf-8", errors="replace")
    target = next((program.parent / found for found in reversed(_SHIM_TARGET.findall(text))), None)
    if target and target.is_file():
        if target.suffix.lower() == ".exe":
            return [str(target)]
        own = program.with_name("node.exe")
        node = str(own) if own.is_file() else shutil.which("node.exe")
        if node and re.search(r"\bnode\b", text):
            return [node, str(target)]
    raise OSError(f"{program} bir komut dosyası ve arkasındaki program bulunamadı. Aracın .exe sürümünü kur.")


if WINDOWS:
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.CreateJobObjectW.restype = ctypes.c_void_p
    _kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    _kernel.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    _kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _kernel.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    _kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    _resume = ctypes.WinDLL("ntdll").NtResumeProcess
    _resume.argtypes = [ctypes.c_void_p]
    _CREATE_SUSPENDED = 0x00000004
    _KILL_ON_JOB_CLOSE = 0x00002000

    class Program(subprocess.Popen):
        """A running tool in a job object, which also ends the tool and its programs if this program is killed."""

        def __init__(self, args, **options):
            args = [*real_command(args[0]), *map(str, args[1:])]
            if len(subprocess.list2cmdline(args)) > _COMMAND_LIMIT:
                raise OSError("Mesaj Windows'un komut sınırını (32 bin karakter) aşıyor. Uzun içeriği bir dosyaya yaz "
                              "ve mesajda yolunu ver.")
            self._job = None
            # It must not start another program before it is in the job.
            super().__init__(args, creationflags=_CREATE_SUSPENDED, **options)
            try:
                self._job = _kernel.CreateJobObjectW(None, None)
                self._limit(_KILL_ON_JOB_CLOSE)
                if not _kernel.AssignProcessToJobObject(self._job, int(self._handle)):
                    raise ctypes.WinError(ctypes.get_last_error())
            except OSError:
                self.kill()
                raise
            _resume(int(self._handle))

        def _limit(self, flags):
            # JOBOBJECT_EXTENDED_LIMIT_INFORMATION of 64-bit Windows, all zero except for LimitFlags.
            limits = (ctypes.c_uint32 * 36)()
            limits[4] = flags
            if not _kernel.SetInformationJobObject(self._job, 9, limits, ctypes.sizeof(limits)):
                raise ctypes.WinError(ctypes.get_last_error())

        def __exit__(self, *error):
            try:
                super().__exit__(*error)
            finally:
                job, self._job = self._job, None
                if job:
                    # What the tool has left running on purpose goes on, as on the other systems.
                    _kernel.SetInformationJobObject(job, 9, (ctypes.c_uint32 * 36)(), 144)
                    _kernel.CloseHandle(job)

        def communicate(self, input=None, timeout=None):
            deadline = None if timeout is None else time.monotonic() + timeout
            while True:  # Nothing can interrupt a wait on Windows, so Ctrl-C has to come between short ones.
                left = 0.5 if deadline is None else max(0, min(0.5, deadline - time.monotonic()))
                try:
                    return super().communicate(input, timeout=left)
                except subprocess.TimeoutExpired:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise
                    input = None

        def stop(self):
            if self._job:
                _kernel.TerminateJobObject(self._job, 1)
            self.wait()
else:
    def _signal(pid, number):
        try:
            os.kill(pid, number)
        except (ProcessLookupError, PermissionError):
            return False
        return True

    def _process_tree(root):
        """A program and everything it has started, also in other process groups."""
        children = {}
        try:
            listing = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout
        except OSError:
            listing = ""
        for line in listing.splitlines():
            pid, parent = map(int, line.split())
            children.setdefault(parent, []).append(pid)
        tree = [root]
        for pid in tree:  # Grows while it is read.
            tree.extend(children.get(pid, ()))
        return tree

    class Program(subprocess.Popen):
        """A running tool that can be stopped together with every program it has started.

        The `codex` command is a wrapper and OpenCode moves its server to another process group, so
        stopping only the first process or its group would leave the agent editing files.
        """

        def stop(self):
            tree, known = [], -1
            while len(tree) > known:  # Freeze them first: a program started after the listing would escape.
                known = len(tree)
                tree = _process_tree(self.pid)
                for pid in tree:
                    _signal(pid, signal.SIGSTOP)
            for number in (signal.SIGTERM, signal.SIGKILL):
                tree = [pid for pid in tree if _signal(pid, number)]
                for pid in tree:
                    _signal(pid, signal.SIGCONT)
                deadline = time.monotonic() + STOP_GRACE
                while tree and time.monotonic() < deadline:
                    time.sleep(0.05)
                    self.poll()
                    tree = [pid for pid in tree if _signal(pid, 0)]
