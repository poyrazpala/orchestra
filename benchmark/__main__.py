"""Run the Orchestra benchmark CLI via `python3 -m benchmark`."""

from pathlib import Path
import sys

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import system
from benchmark.orchestra_benchmark_cli import main


if __name__ == "__main__":
    system.prepare()
    raise SystemExit(main())
