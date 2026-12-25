"""Run every test file in its own process, several at a time.

    python3 -m tests.run                     all Python tests
    python3 -m tests.run security launcher   only files whose name contains a word
    python3 -m tests.run --coverage          also measure line coverage (requirements-dev.txt)

The Codex panel has its own Rust tests: ./orchestra test
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
# The slowest files start first so they do not run alone at the end.
SLOW = ("test_orchestra_benchmark_matrix", "test_orchestra", "test_security")


def discover(words):
    files = [path for path in TESTS.glob("test_*.py") if not words or any(word in path.name for word in words)]
    order = {name: index for index, name in enumerate(SLOW)}
    return sorted(files, key=lambda path: (order.get(path.stem, len(SLOW)), path.name))


def command(path, coverage):
    # UTF-8 only for the tests themselves. The programs under test have to cope with the code page of Windows.
    prefix = [sys.executable, "-X", "utf8", "-m"]
    if coverage:
        prefix += ["coverage", "run", "--parallel-mode", f"--source={ROOT}", "--omit=*/tests/*,*/.orchestra/*", "-m"]
    return prefix + ["unittest", "tests." + path.stem]


def summarize(code, output):
    """Return (tests run, passed). A file that runs no tests counts as a failure."""
    match = re.search(r"^Ran (\d+) tests? in", output, re.M)
    count = int(match[1]) if match else 0
    return count, code == 0 and count > 0


def run(path, coverage, timeout, environment):
    started = time.monotonic()
    try:
        done = subprocess.run(command(path, coverage), cwd=ROOT, env=environment, timeout=timeout, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        code, output = done.returncode, done.stdout
    except subprocess.TimeoutExpired as exc:
        code, output = 124, (exc.stdout or b"").decode(errors="replace") + f"\nTimed out after {timeout} s."
    return path, *summarize(code, output), output, time.monotonic() - started


def main(argv=None):
    parser = argparse.ArgumentParser(description="Orchestra tests")
    parser.add_argument("words", nargs="*", help="run only files whose name contains one of these words")
    parser.add_argument("-j", "--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    parser.add_argument("--timeout", type=int, default=300, help="seconds allowed for one file")
    parser.add_argument("--coverage", action="store_true")
    args = parser.parse_args(argv)
    files = discover(args.words)
    if not files:
        parser.error("no test file matches")
    total, failed, started = 0, [], time.monotonic()
    with tempfile.TemporaryDirectory() as scratch:
        environment = {**os.environ, "COVERAGE_FILE": str(Path(scratch) / "coverage")}
        with ThreadPoolExecutor(max(1, args.jobs)) as pool:
            jobs = [pool.submit(run, path, args.coverage, args.timeout, environment) for path in files]
            for job in as_completed(jobs):
                path, count, passed, output, seconds = job.result()
                total += count
                print(f'{"ok  " if passed else "FAIL"} {path.name:42} {count:4} tests {seconds:6.1f} s', flush=True)
                if not passed:
                    failed.append((path.name, output))
        for name, output in failed:
            print(f"\n===== {name}\n{output.rstrip()}")
        if args.coverage:
            for action in (["combine", "--quiet"], ["report", "--show-missing", "--skip-covered"]):
                subprocess.run([sys.executable, "-m", "coverage", *action], cwd=ROOT, env=environment, check=False)
    print(f"\n{total} tests in {len(files)} files, {time.monotonic() - started:.0f} s: "
          + (f"{len(failed)} file(s) FAILED: " + ", ".join(name for name, _ in failed) if failed else "all passed"))
    return int(bool(failed))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
