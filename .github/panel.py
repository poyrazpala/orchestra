"""Compile the Codex panel on GitHub Actions: `python .github/panel.py test` or `build`.

This takes an hour or more, so a push that changes nothing in the panel ends at once. BEFORE is the
commit that the branch had before the push.
"""
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("native", "core/panel.py", "core/system.py", ".github/panel.py")


def changed():
    before = os.environ.get("BEFORE", "")
    known = subprocess.run(["git", "cat-file", "-e", f"{before}^{{commit}}"], cwd=ROOT, stderr=subprocess.DEVNULL)
    return known.returncode or subprocess.run(["git", "diff", "--quiet", before, "HEAD", "--", *SOURCES], cwd=ROOT).returncode


def main(task):
    if not changed():
        print("Nothing in the panel has changed.")
        return 0
    lines = []
    with subprocess.Popen([sys.executable, "orchestra", task], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace") as process:
        for line in process.stdout:
            print(line, end="", flush=True)
            lines.append(line)
    if process.returncode:  # Shown on the page of the run.
        end = "".join(lines)[-3500:].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"::error title=orchestra {task}::{end}")
    return process.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
