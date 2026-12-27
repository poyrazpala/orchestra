"""The hard tasks must be solvable, notice every mistake, and never run foreign code outside the sandbox."""
import tests  # Must stay first: isolates settings, tools and the network.

from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from itertools import permutations, product
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmark.hard import cli, puzzles, sandbox
from benchmark.hard.tasks import FOLDER, TASKS, bugs, damage, grade_program, read_folder, show_files
from benchmark.orchestra_benchmark import (
    CandidateSpec, ProviderLimitError, RawTrialResponse, load_benchmark_run, refresh_optimized_profile
)
from benchmark.orchestra_benchmark_cli import build_show_dto

needs_sandbox = unittest.skipIf(sandbox.problem(), sandbox.problem())


def right(name):
    return read_folder(FOLDER / name / "right")


@needs_sandbox
class Programs(unittest.TestCase):
    def test_right_programs_pass_every_check(self):
        for name in ("stock", "merge", "queue", "calc"):
            with self.subTest(task=name):
                self.assertEqual(TASKS[name].grade(show_files(right(name)))["failed"], [])

    def test_given_programs_do_not_pass(self):
        for name in ("stock", "queue", "calc"):
            with self.subTest(task=name):
                given = TASKS[name].prompt.split("The project:")[1]
                self.assertLess(TASKS[name].grade(given)["score"], 0.5)

    def test_every_single_mistake_is_found_by_a_named_check(self):
        jobs = [(name, bug) for name in ("queue", "calc") for bug in bugs(name)]
        with ThreadPoolExecutor(4) as pool:
            grades = pool.map(lambda job: grade_program(job[0], {}, show_files(damage(right(job[0]), [job[1]]))), jobs)
            for (name, bug), grade in zip(jobs, grades):
                with self.subTest(task=name, mistake=bug[2]):
                    self.assertTrue([check for check in grade["failed"] if "random" not in check])

    def test_good_tests_reject_every_wrong_program(self):
        for name in ("limiter", "share"):
            with self.subTest(task=name):
                text = show_files({"tests.py": (FOLDER / name / "good_tests.py").read_text(encoding="utf-8")})
                self.assertEqual(TASKS[name].grade(text)["failed"], [])

    def test_tests_that_are_too_long_do_not_count(self):
        for body in ("x = 1\n" * 71, f"x = {'1' * 120}\n"):
            self.assertIn("too long", TASKS["share"].grade(show_files({"tests.py": body}))["note"])

    def test_a_wrong_test_does_not_count(self):
        grade = TASKS["share"].grade(show_files({"tests.py": "def test_x():\n    assert False\n"}))
        self.assertEqual(len(grade["failed"]), len(bugs("share")) + 1)

    def test_answers_without_a_usable_program(self):
        self.assertEqual(TASKS["merge"].grade("I cannot do this.")["score"], 0)
        self.assertEqual(TASKS["merge"].grade(show_files({"merge3.py": "def ("}))["note"], "the program did not load")
        self.assertEqual(TASKS["merge"].grade(show_files({"../merge3.py": "x = 1"}))["score"], 0)


@needs_sandbox
class Sandbox(unittest.TestCase):
    def test_code_cannot_leave_its_folder(self):
        with tempfile.TemporaryDirectory() as outside:
            main = f"""
import os, socket
from sandbox_tools import attempt
def program(): os.fork()
def network(): socket.create_connection(("127.0.0.1", 9), 1)
def listen(): socket.create_server(("127.0.0.1", 0))
def home(): os.listdir({str(Path.home())!r})
def outside(): open({str(Path(outside).resolve() / 'x')!r}, "w")
def inside(): open("x", "w").write("x")
def endless():
    while True: pass
report({{f.__name__: attempt(f, 1) for f in (program, network, listen, home, outside, inside, endless)}})
"""
            out = sandbox.run({}, main)
            self.assertEqual(out, {"program": False, "network": False, "listen": False, "home": False, "outside": False,
                                   "inside": True, "endless": False})
            self.assertEqual(list(Path(outside).iterdir()), [])

    def test_code_that_hangs_or_breaks_gives_none(self):
        self.assertIsNone(sandbox.run({}, "import time; time.sleep(60)", timeout=1))
        self.assertIsNone(sandbox.run({}, "raise SystemExit"))


class Puzzles(unittest.TestCase):
    def test_the_right_answer_is_needed_exactly(self):
        for name, (_, form, answer) in puzzles.PUZZLES.items():
            with self.subTest(task=name):
                grade = TASKS[name].grade
                self.assertTrue(grade(f"First {{x}}, then\n```json\n{json.dumps(answer)}\n```")["passed"])
                self.assertEqual(grade(form)["score"], 0)
                self.assertEqual(json.loads(form).keys(), answer.keys())
        self.assertEqual(TASKS["plan"].grade(json.dumps({**puzzles.PLAN_ANSWER, "finish": 15.0}))["failed"], ["finish"])

    def test_plan(self):
        def shortest(jobs=puzzles.JOBS, late=(), fixed=()):
            """Move minute by minute through every state, so that agents may also wait."""
            late, fixed = dict(late), dict(fixed)
            agents = list(puzzles.AGENTS)
            states, minute = {(frozenset(), tuple((late.get(agent, 0), "") for agent in agents), "")}, 0
            while True:
                following = set()
                for done, busy, builder in states:
                    done |= {job for left, job in busy if job and not left}
                    if len(done) == len(jobs):
                        return minute
                    options = []
                    for agent, (left, job) in zip(agents, busy):
                        if left:
                            options.append([(left, job)])
                            continue
                        taken = done | {job for _, job in busy}
                        options.append([(0, "")] + [
                            (minutes, job) for job, (minutes, kind, needs) in jobs.items()
                            if job not in taken and set(needs) <= done and kind in puzzles.AGENTS[agent]
                            and fixed.get(job, agent) == agent and not (job == "J" and builder == agent)
                        ])
                    for choice in product(*options):
                        started = [job for _, job in choice if job]
                        if len(set(started)) == len(started):
                            who = next((agent for agent, (_, job) in zip(agents, choice) if job == "D"), builder)
                            following.add((done, tuple((max(left - 1, 0), job) for left, job in choice), who))
                states, minute = following, minute + 1

        self.assertEqual(puzzles.PLAN_ANSWER, {
            "finish": shortest(),
            "finish_late_lee": shortest(late={"Lee": 6}),
            "finish_same_hands": shortest(fixed={"F": "Max", "I": "Max"}),
            "finish_redo": shortest({**puzzles.JOBS, "B": (10, "code", "")}),
        })

    def test_log(self):
        changed, commits, own = {}, {}, {}
        for number, entry in enumerate(puzzles.LOG):
            if entry[0] == "commit":
                commits[entry[1]] = entry[2:4] + (entry[4].split(),)
                changed.update(dict.fromkeys(entry[4].split(), number))
            elif entry[0] == "revert":
                changed.update(dict.fromkeys(commits.pop(entry[1])[2], number))
        for item, (files, _) in puzzles.ITEMS.items():
            since = max(changed.get(name, -1) for name in files.split())
            authors = {author for owner, author, _ in commits.values() if owner == item}
            late = [entry for number, entry in enumerate(puzzles.LOG) if number > since and entry[1] == item]
            tests_ = [entry[2] for entry in late if entry[0] == "test"][-1:]
            reviews = [entry[3] for entry in late if entry[0] == "review" and entry[2] not in authors][-1:]
            own[item] = ("empty" if not authors else "broken" if False in tests_ + reviews else "untested" if not tests_
                         else "unreviewed" if not reviews else "done")

        def below(item):
            return {name for need in puzzles.ITEMS[item][1].split() for name in {need} | below(need)}

        blocked = {item for item in own if own[item] == "done" and any(own[need] != "done" for need in below(item))}
        self.assertEqual(puzzles.LOG_ANSWER, {**own, **dict.fromkeys(blocked, "blocked")})

    def test_counting(self):
        orders = sum(
            all(abs(a - b) != 1 for a, b in zip(row, row[1:])) and all(k != at for at, k in enumerate(row, 1))
            for row in permutations(range(1, 8))
        )
        rows = [row for row in product((0, 1), repeat=4) if sum(row) == 2]
        grids = sum(
            all(sum(column) == 2 for column in zip(*grid))
            and all(grid[i][j] + grid[i][j + 1] + grid[i + 1][j] + grid[i + 1][j + 1] in (1, 2, 3)
                    for i in range(3) for j in range(3))
            for grid in product(rows, repeat=4)
        )
        numbers = sum(sum(map(int, str(n))) == 20 and "0" not in str(n) for n in range(11, 100000, 11))
        # Expected number of draws = sum over n of the chance that after n draws a colour is missing.
        ways = [sum(1 for balls in product((0, 1), repeat=8) if sum(balls) == n) for n in range(8)]
        missing = [sum(1 for balls in product((0, 1), repeat=8) if sum(balls) == n
                       and not (any(balls[:3]) and any(balls[3:6]) and any(balls[6:]))) for n in range(8)]
        draws = sum(Fraction(bad, every) for bad, every in zip(missing, ways))
        self.assertEqual(puzzles.COUNT_ANSWER, {"orders": orders, "grids": grids, "numbers": numbers, "draws": str(draws)})

    def test_houses_have_exactly_one_solution(self):
        rules = {
            "next": lambda a, b: abs(a - b) == 1, "left": lambda a, b: a < b, "apart": lambda a, b: abs(a - b) > 1,
            "two between": lambda a, b: abs(a - b) == 3, "same parity": lambda a, b: (a - b) % 2 == 0,
            "either": lambda a, b, c: (a == b) != (a == c),
        }
        spots, found = list(permutations(range(1, 6))), []
        early = [(n, clue) for n, clue in enumerate(puzzles.CLUES, 1) if not set(clue[2:]) & set(puzzles.DRINKS)]
        late = [(n, clue) for n, clue in enumerate(puzzles.CLUES, 1) if set(clue[2:]) & set(puzzles.DRINKS)]

        def false_in(clues, house, limit):
            wrong = []
            for number, (_, kind, *about) in clues:
                if not rules[kind](*(house[name] for name in about)):
                    wrong.append(number)
                    if len(wrong) > limit:
                        break
            return wrong

        for people, pets in product(spots, repeat=2):
            house = {**dict(zip(puzzles.NAMES, people)), **dict(zip(puzzles.PETS, pets))}
            before = false_in(early, house, 1)
            if len(before) > 1:
                continue
            for drinks in spots:
                house.update(zip(puzzles.DRINKS, drinks))
                wrong = before + false_in(late, house, 1 - len(before))
                if len(wrong) == 1:
                    row = lambda names: sorted(names, key=house.get)
                    found.append({"false_statement": wrong[0], "people": row(puzzles.NAMES), "pets": row(puzzles.PETS),
                                  "drinks": row(puzzles.DRINKS)})
        self.assertEqual(found, [puzzles.HOUSES_ANSWER])


class FakeAdapter:
    def __init__(self, limit_after=99):
        self.calls, self.limit_after = [], limit_after

    def run_case(self, role, candidate, case):
        self.calls.append((role, candidate.model, candidate.effort, case.case_id))
        if len(self.calls) > self.limit_after:
            raise ProviderLimitError("claude reached its usage limit.")
        return RawTrialResponse(json.dumps(puzzles.PLAN_ANSWER), 10, 5, 15, latency_ms=2000)


class CommandLine(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.store = self.folder / "hard.json"
        self.problem = patch.object(cli.sandbox, "problem", return_value=None).start()
        self.addCleanup(patch.stopall)

    def run_cli(self, *args, adapter=None):
        adapter = adapter or FakeAdapter()
        out, err = io.StringIO(), io.StringIO()
        with patch.object(cli, "ProviderBenchmarkAdapter", return_value=adapter), redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--store", str(self.store), *args])
        return code, out.getvalue(), err.getvalue(), adapter

    def test_saved_answers_are_not_asked_again(self):
        run = ("run", "--max-calls", "2", "--candidate", "chief=claude:opus:low", "--candidate", "chief=claude:sonnet:low",
               "--task", "plan", "--parallel", "2")
        code, out, _, adapter = self.run_cli(*run)
        self.assertEqual((code, len(adapter.calls)), (0, 2))
        self.assertIn("chief claude opus low: score 100%, solved 1/1, errors 0, median 2.0 s, mean output 5", out)
        self.assertEqual(self.run_cli(*run)[3].calls, [])
        self.assertEqual(json.loads(self.run_cli("show", "--json")[1])[0]["score"], 1)
        self.assertEqual(self.run_cli("regrade")[0], 0)

    def test_report_has_one_table_per_role_and_leaves_out_old_texts(self):
        def answer(text, task, model, score):
            return {"job": {"task": task, "text": text, "role": "chief", "provider": "claude", "model": model, "effort": "low"},
                    "grade": {"score": score}, "latency_ms": 3000, "output_tokens": 7}

        self.store.write_text(json.dumps({"records": [
            answer("old", "plan", "opus", 0), answer("new", "plan", "opus", 0.5), answer("new", "log", "opus", 1),
            answer("new", "plan", "haiku", 1)]}))
        self.assertEqual(self.run_cli("report")[1], """### `chief`

| Model | `plan` | `log` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `haiku` `low` | 100% | – | 100% | 3 s | 7 | 1 |
| `opus` `low` | 50% | 100% | 75% | 3 s | 7 | 2 |
""")
        self.assertIn("missing.json does not exist", self.run_cli("report", "--results", "missing.json")[2])

    def test_call_budget_and_quota(self):
        run = ("run", "--candidate", "chief=claude:opus:low", "--repeats", "2", "--task", "plan", "--max-calls")
        code, _, err, adapter = self.run_cli(*run, "1")
        self.assertEqual((code, adapter.calls), (1, []))
        self.assertIn("2 calls are needed", err)
        code, _, err, _ = self.run_cli(*run, "2", adapter=FakeAdapter(limit_after=1))
        self.assertEqual(code, 1)
        self.assertIn("after the limit resets", err)
        self.assertEqual(len(self.run_cli(*run, "2")[3].calls), 1)

    def test_only_finalists_of_the_matrix_are_asked_in_their_role(self):
        job = lambda role, model, round_: {"job": {"role": role, "round": round_, "case": "x", "candidate": {
            "provider": "claude", "model": model, "effort": "low"}}}
        path = self.folder / "matrix.json"
        path.write_text(json.dumps({"records": [job("chief", "opus", 0), job("chief", "haiku", 0), job("chief", "opus", 1),
                                                job("chief", "opus", 2), job("testing", "sonnet", 1)]}))
        adapter = self.run_cli("run", "--max-calls", "9", "--finalists", str(path), "--task", "plan")[3]
        self.assertEqual(adapter.calls, [("chief", "opus", "low", "plan")])
        with patch.dict("os.environ", {"HOME": str(self.folder), "USERPROFILE": str(self.folder)}):
            again = self.run_cli("run", "--max-calls", "9", "--finalists", "~/matrix.json", "--task", "plan")
        self.assertEqual((again[0], again[3].calls), (0, []))
        path.write_text(json.dumps({"records": [job("chief", "opus", 0)]}))
        self.assertIn("no finalists", self.run_cli("run", "--max-calls", "9", "--finalists", str(path))[2])

    def test_a_computer_that_cannot_run_answers_says_so_before_anything_else(self):
        self.problem.return_value = "The hard tasks need something."
        for args in (("run", "--max-calls", "9", "--finalists", "missing.json"), ("regrade",)):
            with self.subTest(args=args):
                code, _, err, adapter = self.run_cli(*args)
                self.assertEqual((code, err, adapter.calls), (1, "error: The hard tasks need something.\n", []))
        self.assertEqual([self.run_cli(command)[0] for command in ("list", "show")], [0, 0])

    def test_wrong_input(self):
        for args in (("--candidate", "boss=claude:opus"), ("--candidate", "chief=opus"), (), ("--parallel", "9")):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli("run", "--max-calls", "9", *args)[0], 1)
        self.store.write_text("[]")
        self.assertEqual(self.run_cli("show")[0], 1)
        self.assertIn("reasoning houses", self.run_cli("list")[1])


class Sets(unittest.TestCase):
    """`publish` builds the four sets of the panel from saved answers."""

    # Every model answers `plan` and `log` twice and alike: score, seconds, output tokens and easy answers out of 15.
    MODELS = {
        "claude:right:low": (1, 50, 900, 15),
        "claude:quick:low": (0.95, 20, 800, 15),
        "codex:short": (0.94, 60, 100, 14),
        "codex:cheap": (0.93, 70, 5000, 15),
        "codex:wrong": (0.92, 1, 1, 15),
        "codex:guess": (1, 1, 1, 13),
    }
    PRICES = {"claude:right": 4, "claude:quick": 4, "codex:short": 9, "codex:cheap": 0.1, "codex:wrong": 0, "codex:guess": 0}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {"ORCHESTRA_HOME": str(self.folder)}).start()
        patch.object(cli, "snapshot_catalogs", side_effect=lambda used: {
            provider: [{"model": name.split(":")[1], "efforts": ["low"]} for name in self.MODELS if name.startswith(provider)]
            for provider in used
        }).start()
        self.hard, self.easy = [], []
        for name, (score, seconds, output, right) in self.MODELS.items():
            candidate = CandidateSpec(*name.split(":"))
            self.hard += [
                {"job": cli.job_key(TASKS[task], candidate, repeat), "grade": {"score": score, "passed": score == 1},
                 "error": None, "latency_ms": seconds * 1000, "input_tokens": 1000, "output_tokens": output}
                for task in ("plan", "log") for repeat in (1, 2)
            ]
            self.easy += [
                {"job": {"role": "chief", "candidate": candidate.to_assignment(), "round": 0, "case": number},
                 "trial": {"passed": number < right}}
                for number in range(15)
            ]

    def publish(self, *extra):
        for name, content in {
            "hard": {"records": self.hard}, "easy": {"records": self.easy},
            "rates": {"currency": "USD", "models": {
                name: {"input_usd_per_1m": price, "output_usd_per_1m": price} for name, price in self.PRICES.items()}},
        }.items():
            (self.folder / f"{name}.json").write_text(json.dumps(content))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["publish", "--results", str(self.folder / "hard.json"),
                             "--matrix", str(self.folder / "easy.json"), *extra])
        store = self.folder / "benchmark-results.json"
        return code, out.getvalue() + err.getvalue(), load_benchmark_run(store) if store.exists() else None

    def chief(self, run):
        return {profile: roles["chief"]["model"] for profile, roles in run.profiles.items() if "chief" in roles}

    def test_each_set_has_its_own_rule(self):
        code, out, run = self.publish("--rates", str(self.folder / "rates.json"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.chief(run), {
            "quality": "right", "token_savings": "short", "economic": "cheap", "optimized": "quick"})
        self.assertIn("chief claude right low: 100%, 50 s, 900 output tokens, $0.0076", out)
        self.assertEqual(run.omitted_roles["quality"], ("reasoning", "execution", "debugging", "testing"))
        self.assertTrue(all(row["eligible"] for row in build_show_dto(run)["summary"]))
        with self.assertRaisesRegex(ValueError, "orchestra-hard publish"):
            refresh_optimized_profile(run)

    def test_unmeasured_values_and_old_answers_do_not_count(self):
        for record in self.hard:
            if record["job"]["model"] == "short":
                record["output_tokens"] = None
            if record["job"]["model"] == "quick":
                record["job"]["text"] = "old"
            if record["job"]["model"] == "right":
                record["input_tokens"] = None
        run = self.publish("--rates", str(self.folder / "rates.json"))[2]
        self.assertEqual(self.chief(run), {
            "quality": "right", "token_savings": "right", "economic": "cheap", "optimized": "right"})
        self.assertEqual(self.publish()[2].profiles["economic"], {})

    def test_tool_roles_of_the_old_sets_stay(self):
        store = self.folder / "benchmark-results.json"
        self.publish()
        saved = json.loads(store.read_text())
        research = {"provider": "codex", "model": "short"}
        saved["profiles"]["optimized"]["research"] = research
        store.write_text(json.dumps(saved))
        run = self.publish()[2]
        self.assertEqual(run.profiles["optimized"]["research"], research)
        self.assertEqual(run.omitted_roles["optimized"][-2:], ("image_generation", "computer_use"))

    def test_nothing_is_saved_without_a_complete_model(self):
        every, easy = self.hard, self.easy
        for hard in ([r for r in every if r["job"]["task"] == "plan"], [r for r in every if r["job"]["repeat"] == 1],
                     [r for r in every if (r["job"]["task"], r["job"]["repeat"]) != ("log", 2)]):
            self.hard = hard
            code, out, run = self.publish()
            self.assertEqual((code, run), (1, None))
            self.assertIn("No model passed", out)
        # The same two easy answers from two files are still two.
        self.hard, self.easy = every, [record for record in easy if record["job"]["case"] < 2] * 2
        self.assertEqual(self.publish()[0], 1)

    def test_a_missing_or_wrong_file_changes_nothing(self):
        for option, file, message in (("--results", "typo.json", "does not exist"), ("--matrix", "typo.json", "does not exist"),
                                      ("--matrix", "hard.json", "--matrix those of the matrix")):
            with self.subTest(option=option, file=file):
                code, out, run = self.publish(option, str(self.folder / file))
                self.assertEqual((code, run), (1, None))
                self.assertIn(message, out)


if __name__ == "__main__":
    unittest.main()
