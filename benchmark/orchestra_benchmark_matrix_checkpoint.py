"""Atomic checkpoints with one writer per matrix run."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .orchestra_benchmark import BenchmarkValidationError, FORBIDDEN_STORE_FILENAMES
from .orchestra_benchmark_cases import rename_role


@contextmanager
def lock_checkpoint(path: Path):
    forbidden = FORBIDDEN_STORE_FILENAMES | {
        "benchmark-results.json", "orchestra-active-set.json", "auth.json",
    }
    if path.name in forbidden or path.is_symlink():
        raise BenchmarkValidationError("Checkpoint path is reserved or is a symbolic link.")
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise BenchmarkValidationError("Checkpoint is already in use.") from exc
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise BenchmarkValidationError("Checkpoint must be a regular file.")
        yield
    finally:
        os.close(fd)


def load_checkpoint(path, header, old_fixtures):
    """Read the state for `header`. `old_fixtures` is the fingerprint from before `chef` became `chief`."""
    if not path.exists():
        return {"header": header, "records": [], "reserved": None}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise BenchmarkValidationError("Invalid checkpoint JSON.") from exc
    if isinstance(state, dict) and state.get("header") == {**header, "fixtures": old_fixtures}:
        state = {**rename_role(state), "header": header}
    if (
        not isinstance(state, dict)
        or set(state) != {"header", "records", "reserved"}
        or state["header"] != header
        or not isinstance(state["records"], list)
    ):
        raise BenchmarkValidationError(
            "Checkpoint format, catalog, fixtures, timeout, or rates differ from this plan."
        )
    return state


def save_checkpoint(path, state):
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump(state, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
