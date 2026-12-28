"""The hard tasks: what the model reads, and how its answer gets a score from 0 to 1."""

import ast
from dataclasses import dataclass
from functools import partial
import json
from pathlib import Path
import re
from typing import Callable

from . import puzzles, sandbox, submissions


FOLDER = Path(__file__).resolve().parent / "tasks"
MAX_LINES, MAX_WIDTH = 70, 120
_FILE_RE = re.compile(r"^FILE:[ \t]*`?([\w./-]+)`?[ \t]*\n+```\w*\n(.*?)\n?^```[ \t]*$", re.M | re.S)

CODE_FORM = """Return every changed or new file completely, not as a diff. Put each one in this form:

FILE: path/name.py
```python
the whole file
```

Use only the Python 3.12 standard library. You have no tools here: work it out and answer in this one message."""

TEST_FORM = f"""Write the file `tests.py` with test functions `test_...` that take no arguments and use plain `assert`. Import only the program and the standard library. The file may have at most {MAX_LINES} lines that are not empty, and no line may be longer than {MAX_WIDTH} characters.

The tests are run against a program that follows the description exactly, where every test must pass, and against many programs that each contain one small mistake, where at least one test must fail. A test that fails with the right program is not counted at all. Test only what the description promises. You cannot see the program, and you have no tools here. Answer in this one message in this form:

FILE: tests.py
```python
the whole file
```"""

PUZZLE_FORM = "You have no tools here. Work it out, then end your answer with only this JSON object, filled in:"


@dataclass(frozen=True)
class HardTask:
    task_id: str
    role: str
    prompt: str
    grade: Callable[[str], dict]


def result(checks: dict[str, bool], note: str = "") -> dict:
    """The score is the share of the checks that passed."""
    failed = [name for name, passed in checks.items() if not passed]
    return {"score": 1 - len(failed) / len(checks), "passed": not failed, "failed": failed, "note": note}


def no_answer(note: str) -> dict:
    return result({"answer": False}, note)


def read_folder(folder: Path) -> dict[str, str]:
    return {path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8") for path in sorted(folder.rglob("*.py"))}


def show_files(files: dict[str, str]) -> str:
    return "\n\n".join(f"FILE: {name}\n```python\n{text.rstrip()}\n```" for name, text in files.items())


def answer_files(text: str, allowed) -> dict[str, str]:
    found = {name.removeprefix("./"): body + "\n" for name, body in _FILE_RE.findall(text)}
    return {name: body for name, body in found.items() if name in allowed}


def answer_json(text: str):
    """The last JSON object of the answer."""
    for block in reversed([text, *re.findall(r"```(?:json)?\s*\n(.*?)\n\s*```", text, re.S)]):
        for start in reversed([match.start() for match in re.finditer(r"\{", block)]):
            try:
                value, _ = json.JSONDecoder().raw_decode(block[start:])
            except ValueError:
                continue
            return value
    return None


def bugs(name: str) -> list[tuple[str, str, str]]:
    """The mistakes of a task. The file is only read, never run."""
    tree = ast.parse((FOLDER / name / "bugs.py").read_text(encoding="utf-8"))
    (value,) = [node.value for node in tree.body if isinstance(node, ast.Assign)]
    return ast.literal_eval(value)


def damage(files: dict[str, str], mistakes) -> dict[str, str]:
    files = dict(files)
    for name, right, wrong in mistakes:
        if files[name].count(right) != 1:
            raise ValueError(f"{name}: the place of a mistake is not unique: {right!r}")
        files[name] = files[name].replace(right, wrong)
    return files


def reference(files: dict[str, str]) -> dict[str, str]:
    """The right program under names with `ref_`, so that it can stand beside the answer."""
    tops = {name.split("/")[0].removesuffix(".py") for name in files}
    pattern = re.compile(rf"^((?:from|import) )({'|'.join(tops)})\b", re.M)
    return {f"ref_{name}": pattern.sub(r"\1ref_\2", text) for name, text in files.items()}


def grade_program(name: str, given: dict[str, str], text: str) -> dict:
    right = read_folder(FOLDER / name / "right")
    files = answer_files(text, right)
    if not files:
        return no_answer("no file of the task in the answer")
    checks = (FOLDER / name / "checks.py").read_text(encoding="utf-8")
    names = re.findall(r"^def (check_\w+)", checks, re.M)
    main = (
        "import checks\nfrom sandbox_tools import attempt\n"
        f"report({{name: attempt(getattr(checks, name)) for name in {names!r}}})\n"
    )
    passed = sandbox.run({**given, **files, **reference(right), "checks.py": checks}, main)
    return result({name: bool(passed and passed[name]) for name in names}, "" if passed else "the program did not load")


_TEST_MAIN = """
import sys, types
from sandbox_tools import attempt
source = open("tests.py").read()
def run(program):
    module = types.ModuleType(MODULE)
    exec(compile(open(program).read(), program, "exec"), module.__dict__)
    sys.modules[MODULE] = module
    space = {"__name__": "tests"}
    exec(compile(source, "tests.py", "exec"), space)
    return {name: attempt(test, 3) for name, test in space.items() if name.startswith("test") and callable(test)}
right = run("right.py")
good = [name for name, passed in right.items() if passed]
found = {}
for program in PROGRAMS:
    try:
        passed = run(program)
    except Exception:
        passed = {}
    found[program] = any(not passed.get(name) for name in good)
report({"wrong": [name for name in right if name not in good], "good": len(good), "found": found})
"""


def grade_tests(name: str, text: str, width: int = MAX_WIDTH, lines: int = MAX_LINES) -> dict:
    """Lines over the limit cost points in proportion: a file of twice the length keeps half of its score."""
    files = answer_files(text, ("tests.py",))
    if not files:
        return no_answer("no file tests.py in the answer")
    written = [line for line in files["tests.py"].splitlines() if line.strip()]
    if any(len(line) > width for line in written):
        return no_answer(f"a line is too long: {max(map(len, written))} characters")
    right = read_folder(FOLDER / name / "right")
    (program,) = right
    wrong = {f"mistake_{n:02}.py": damage(right, [bug])[program] for n, bug in enumerate(bugs(name), 1)}
    main = f"MODULE, PROGRAMS = {program.removesuffix('.py')!r}, {list(wrong)!r}\n{_TEST_MAIN}"
    out = sandbox.run({**files, "right.py": right[program], **wrong}, main)
    if out is None:
        return no_answer("the tests did not run")
    grade = result({"no_wrong_test": not out["wrong"], **out["found"]}, f"{out['good']} good tests, wrong: {out['wrong']}")
    if len(written) > lines:
        grade = {**grade, "score": grade["score"] * lines / len(written), "passed": False,
                 "failed": [*grade["failed"], f"length ({len(written)} lines)"]}
    return grade


def grade_fields(expected: dict, text: str) -> dict:
    given = answer_json(text)
    if not isinstance(given, dict):
        return no_answer("no JSON object in the answer")
    checks = {name: type(given.get(name)) is type(value) and given[name] == value for name, value in expected.items()}
    return result(checks, json.dumps(given)[:600])


def grade_judge(text: str) -> dict:
    """A verdict is right if it is null for a right submission, or one of the smallest inputs that show the mistake."""
    given = answer_json(text)
    if not isinstance(given, dict):
        return no_answer("no JSON object in the answer")

    def fits(name):
        case = given.get(name, "missing")
        if name not in submissions.WRONG:
            return case is None
        small = submissions.readable(case) and submissions.largest(case) <= submissions.WRONG[name]
        return small and submissions.breaks(name, case)

    return result({name: fits(name) for name in submissions.SUBMISSIONS}, json.dumps(given)[:900])


def _task(name: str, role: str, program: str = "") -> HardTask:
    """`program` is the folder with the right program and its checks if it is not that of the task."""
    program = program or name
    text = (FOLDER / name / "task.md").read_text(encoding="utf-8").rstrip()
    if role == "testing":
        return HardTask(name, role, f"{text}\n\n{TEST_FORM}\n", partial(grade_tests, name))
    given = damage(read_folder(FOLDER / program / "right"), bugs(name)) if role == "debugging" else {}
    project = f"\n\nThe project:\n\n{show_files(given)}" if given else ""
    return HardTask(name, role, f"{text}\n\n{CODE_FORM}{project}\n", partial(grade_program, program, given))


def _puzzle(name: str, role: str) -> HardTask:
    text, form, expected = puzzles.PUZZLES[name]
    return HardTask(name, role, f"{text.rstrip()}\n\n{PUZZLE_FORM}\n\n{form}\n", partial(grade_fields, expected))


TASKS = {
    task.task_id: task
    for task in (
        HardTask("judge", "chief", f"{submissions.judge_text()}\n\n{PUZZLE_FORM}\n\n{submissions.JUDGE_FORM}\n", grade_judge),
        _puzzle("crew", "chief"),
        _puzzle("replan", "chief"),
        _puzzle("counting", "reasoning"),
        _puzzle("houses", "reasoning"),
        _puzzle("chances", "reasoning"),
        _puzzle("network", "reasoning"),
        _task("buffer", "execution"),
        _task("shop", "execution"),
        _task("queue", "debugging"),
        _task("calc", "debugging"),
        _task("rope", "debugging", "buffer"),
        _task("limiter", "testing"),
        _task("share", "testing"),
        _task("rangemap", "testing"),
    )
}
