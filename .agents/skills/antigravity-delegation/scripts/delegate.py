#!/usr/bin/env python3
"""Give Antigravity one task and print its JSON answer.

A read-only run works on copies of the --file inputs in a temporary folder. A run with --write works in
the current folder.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from core import system
from core.providers import (CATALOG_TIMEOUT, SESSION_TIMEOUT, _copy_selected_files, _executable, _invoke,
                            _staging_root)


def arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("models", help="list the models of Antigravity")
    run = commands.add_parser("run", help="give Antigravity a task", allow_abbrev=False)
    run.add_argument("--model")
    run.add_argument("--conversation", help="id of an earlier run that this one continues")
    run.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"))
    run.add_argument("--timeout", default="2m")
    inputs = run.add_mutually_exclusive_group()
    inputs.add_argument("--file", action="append", default=[], help="input inside the current folder, can be repeated")
    inputs.add_argument("--write", action="store_true", help="allow changes in the current folder")
    run.add_argument("--prompt", dest="option")
    run.add_argument("prompt", nargs="?", help="the task, best after --")
    options = parser.parse_args()
    if options.command == "run":
        options.prompt = options.prompt or options.option
        if not (options.prompt or "").strip():
            run.error("the prompt must not be blank")
    return options


def main():
    options = arguments()
    program = _executable("antigravity")
    # Read-only runs may not read the home folder, so the copies have to be outside it.
    with tempfile.TemporaryDirectory(prefix="agy-delegate-", dir=_staging_root()) as temporary:
        if options.command == "models":
            result = _invoke([program, "models"], cwd=Path(temporary), timeout=CATALOG_TIMEOUT)
            print(result.stdout, end="")
            print(result.stderr, end="", file=sys.stderr)
            return result.returncode
        folder = Path.cwd() if options.write else Path(temporary)
        args = ["--mode", "auto" if options.write else "plan", "--sandbox"]
        if not options.write:
            _copy_selected_files(options.file, Path.cwd(), folder)
            # Plan mode alone still reads any file. Headless agy cannot ask for permission either: an open
            # request ends the turn with an empty answer, while a refusal goes back to the model.
            rules = {"permissions": {"deny": ["command(*)", f"read_file({Path.home()})"]}}
            args.append(f"--settings={json.dumps(rules)}")
        args += ["--output-format", "json", f"--print-timeout={options.timeout}", f"--print={options.prompt}"]
        args += [f"--{name}={value}" for name, value in (("model", options.model), ("effort", options.effort),
                                                         ("conversation", options.conversation)) if value]
        result = _invoke([program, *args], cwd=folder, timeout=SESSION_TIMEOUT)
    try:
        answer = json.loads(result.stdout)
    except ValueError:
        answer = None
    answer = answer if isinstance(answer, dict) else {}
    response, error = answer.get("response"), answer.get("error")
    if not result.returncode and answer.get("status") == "SUCCESS" and isinstance(response, str) and response.strip():
        print(result.stdout, end="")
        return 0
    print(result.stderr, end="", file=sys.stderr)
    if isinstance(error, str) and error:
        print(error, file=sys.stderr)
    elif not result.returncode:
        print("Antigravity did not return one successful JSON response. An empty answer usually means that the model asked "
              f"for a permission, which headless mode cannot grant.\n{result.stdout}", file=sys.stderr)
    return result.returncode or 1


if __name__ == "__main__":
    system.prepare()
    try:
        sys.exit(main())
    except (RuntimeError, OSError) as failure:
        print(f"delegate.py: {failure}", file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        sys.exit(130)
