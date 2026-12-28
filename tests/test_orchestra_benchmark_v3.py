"""Benchmark V3 from the outside: the command line with a stand-in for the models and a temporary results file."""
import tests  # Must stay first: isolates settings, tools and the network.

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest

from benchmark.orchestra_benchmark import ProviderLimitError, RawTrialResponse
from benchmark.orchestra_benchmark_cases import BenchmarkCase
from benchmark.v3 import cli
from benchmark.v3.cases import CASES
from benchmark.v3.grading import first_prompt, grade, second_prompt

TASKS = {"architecture", "delegation", "review", "conflict", "recovery", "requirements", "context", "verification",
         "integration", "end_to_end"}
PARTS = {"outcome", "design", "delegation", "verification"}
REPEATS = 5
SERIES = len(TASKS) * REPEATS  # Answers of one model.
CALLS = SERIES * 2  # Every answer takes two calls.
ONE = ("--task", "review", "--repeats", "1")


def right_first(case):
    return json.dumps({"inspect": case["inspect"]})


def right_second(case):
    return json.dumps(case["expected"])


class FakeAdapter:
    """Answers everything correctly, unless `change(model, task, step, nth)` returns another response or raises."""

    def __init__(self, change=None):
        self.change, self.calls, self.lock = change, [], threading.Lock()

    def run_case(self, role, candidate, case, *, timeout_seconds=None):
        if not isinstance(case, BenchmarkCase):
            raise AssertionError("The real adapter only takes a BenchmarkCase.")
        tasks = [name for name, value in CASES.items() if value["brief"] in case.prompt]
        if len(tasks) != 1:
            raise AssertionError(f"The prompt belongs to {tasks}, not to one task.")
        task = tasks[0]
        step = 1 if case.prompt == first_prompt(CASES[task]) else 2
        key = (candidate.model, task, step)
        with self.lock:
            self.calls.append((role, candidate.provider, candidate.effort, *key))
            nth = sum(call[3:] == key for call in self.calls)
        changed = self.change(*key, nth) if self.change else None
        if isinstance(changed, RawTrialResponse):
            return changed
        text = changed if changed is not None else (right_first if step == 1 else right_second)(CASES[task])
        return RawTrialResponse(text, 10, 5, 15, latency_ms=2000)


class Contract(unittest.TestCase):
    """What the other tests build on."""

    def test_cases(self):
        self.assertEqual(set(CASES), TASKS)
        for name, case in CASES.items():
            with self.subTest(task=name):
                self.assertIn(case["level"], range(1, 6))
                self.assertEqual(len(set(case["inspect"])), 2)
                self.assertLessEqual(set(case["inspect"]), set(case["tools"]))
                self.assertEqual((set(case["questions"]), set(case["expected"])), (PARTS, PARTS))
                for part, answers in case["expected"].items():
                    self.assertTrue(answers)
                    for answer in answers:
                        self.assertIn(answer, case["questions"][part])

    def test_prompts_show_only_the_chosen_evidence(self):
        for name, case in CASES.items():
            with self.subTest(task=name):
                first = first_prompt(case)
                self.assertIn(case["brief"], first)
                self.assertNotIn(case["update"], first)
                for tool, output in case["tools"].items():
                    self.assertIn(tool, first)
                    self.assertNotIn(output, first)
                second = second_prompt(case, right_first(case))
                for text in (case["brief"], case["update"], *case["questions"].values()):
                    self.assertIn(text, second)
                for tool, output in case["tools"].items():
                    (self.assertIn if tool in case["inspect"] else self.assertNotIn)(output, second)

    def test_grades(self):
        for name, case in CASES.items():
            with self.subTest(task=name):
                first, second = right_first(case), right_second(case)
                self.assertEqual(grade(case, first, second), dict.fromkeys(PARTS, 1))
                self.assertEqual(grade(case, "broken", "broken"), dict.fromkeys(PARTS, 0))
                # Half of the verification comes from the evidence that was chosen.
                wrong = json.dumps({"inspect": [tool for tool in case["tools"] if tool not in case["inspect"]][:2]})
                self.assertEqual(grade(case, wrong, second),{**dict.fromkeys(PARTS, 1), "verification": 0.5})


class CommandLine(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Path(folder.name) / "v3.json"

    def cli(self, *args, adapter=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(["--store", str(self.store), *args], adapter=adapter or FakeAdapter())
            except SystemExit as stop:  # argparse
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def run_models(self, *models, change=None, calls=None, more=()):
        """Exit code, error output and the adapter with its calls."""
        adapter = FakeAdapter(change)
        candidates = [part for model in models for part in ("--candidate", f"chief=claude:{model}:low")]
        budget = str(CALLS * len(models) if calls is None else calls)
        code, _, err = self.cli("run", *candidates, "--max-calls", budget, *more, adapter=adapter)
        return code, err, adapter

    def rows(self):
        """The rows of `show --json` by model. The name of a row also has the effort."""
        code, out, err = self.cli("show", "--json")
        self.assertEqual(code, 0, err)
        rows = json.loads(out)
        found = {}
        for row in rows:
            self.assertLessEqual({"model", "eligible", "score", "worst", "answers", "errors", "leader"}, set(row))
            self.assertIn("low", row["model"])
            for name in ("worst", "score"):
                self.assertTrue(0 <= row[name] <= 1, row)
            self.assertIs(type(row["eligible"]), bool)
            self.assertIs(type(row["leader"]), bool)
            found[next(model for model in ("opus", "sonnet", "haiku") if model in row["model"])] = row
        self.assertEqual(len(found), len(rows), "one row for each model")
        return found

    def test_list_names_every_task_without_a_call(self):
        adapter = FakeAdapter()
        code, out, _ = self.cli("list", adapter=adapter)
        self.assertEqual((code, adapter.calls), (0, []))
        for task in TASKS:
            self.assertIn(task, out)
        self.assertFalse(self.store.exists())

    def test_dry_run_calls_nothing_and_saves_nothing(self):
        code, err, adapter = self.run_models("opus", more=("--dry-run",))
        self.assertEqual((code, adapter.calls), (0, []), err)
        self.assertFalse(self.store.exists())
        self.run_models("opus", more=("--task", "review", "--repeats", "1"))
        before = self.store.read_bytes()
        code, err, adapter = self.run_models("opus", more=("--dry-run",))
        self.assertEqual((code, adapter.calls, self.store.read_bytes()), (0, [], before), err)

    def test_budget_counts_both_calls_and_is_checked_before_the_first(self):
        code, _, adapter = self.run_models("opus", calls=CALLS - 1)
        self.assertNotEqual(code, 0)
        self.assertEqual(adapter.calls, [])
        code, err, adapter = self.run_models("opus", calls=CALLS)
        self.assertEqual((code, len(adapter.calls)), (0, CALLS), err)

    def test_right_answers_to_every_task_five_times(self):
        code, err, adapter = self.run_models("opus")
        self.assertEqual(code, 0, err)
        wanted = {("chief", "claude", "low", "opus", task, step): REPEATS for task in TASKS for step in (1, 2)}
        self.assertEqual(Counter(adapter.calls), wanted)
        row = self.rows()["opus"]
        self.assertEqual((row["score"], row["worst"], row["answers"], row["errors"]), (1, 1, SERIES, 0))
        self.assertTrue(row["eligible"])

    def test_only_the_named_task(self):
        code, err, adapter = self.run_models("opus", calls=4, more=("--task", "conflict", "--repeats", "2"))
        self.assertEqual(code, 0, err)
        self.assertEqual({call[4] for call in adapter.calls}, {"conflict"})
        self.assertEqual(self.rows()["opus"]["answers"], 2)

    def test_close_scores_share_the_lead_and_a_weak_model_does_not(self):
        def change(model, task, step, nth):
            if step == 2 and (model == "haiku" or (model == "sonnet" and task == "review" and nth == 1)):
                return json.dumps({**CASES[task]["expected"], "design": ["no-such-option"]})

        code, err, _ = self.run_models("opus", "sonnet", "haiku", change=change)
        self.assertEqual(code, 0, err)
        rows = self.rows()
        self.assertLess(rows["sonnet"]["score"], rows["opus"]["score"])
        self.assertLess(rows["haiku"]["score"], rows["sonnet"]["score"])
        self.assertEqual({model: row["leader"] for model, row in rows.items()},
                         {"opus": True, "sonnet": True, "haiku": False})

    def test_time_does_not_decide_between_equally_good_models(self):
        def change(model, task, step, nth):
            text = (right_first if step == 1 else right_second)(CASES[task])
            return RawTrialResponse(text, 10, 5, 15, latency_ms=1000 if model == "opus" else 800_000)

        code, err, _ = self.run_models("opus", "sonnet", change=change)
        self.assertEqual(code, 0, err)
        rows = self.rows()
        self.assertGreaterEqual(rows["opus"]["score"], rows["sonnet"]["score"])
        self.assertEqual([rows[model]["leader"] for model in ("opus", "sonnet")], [True, True])

    def test_json_has_the_results_of_every_task(self):
        def change(model, task, step, nth):
            if (task, step, nth) == ("review", 2, 1):
                return RawTrialResponse("", error="timeout")

        self.run_models("opus", change=change)
        tasks = self.rows()["opus"]["tasks"]
        self.assertEqual(set(tasks), TASKS)
        for task, row in tasks.items():
            with self.subTest(task=task):
                failed = task == "review"
                self.assertEqual((row["answers"], row["errors"], row["worst"]), (REPEATS, int(failed), 1 - failed))
                self.assertAlmostEqual(row["mean"], 0.8 if failed else 1)

    def test_an_incomplete_series_cannot_lead(self):
        self.run_models("opus")
        self.run_models("sonnet", more=("--repeats", str(REPEATS - 1)))
        self.run_models("haiku", more=("--task", "review"))
        rows = self.rows()
        self.assertEqual([rows[model]["answers"] for model in ("opus", "sonnet", "haiku")],
                         [SERIES, SERIES - len(TASKS), REPEATS])
        self.assertEqual([rows[model]["eligible"] for model in ("opus", "sonnet", "haiku")], [True, False, False])
        # The only complete model has nobody to lead.
        self.assertEqual([rows[model]["leader"] for model in ("opus", "sonnet", "haiku")], [False, False, False])

    def test_resume_asks_only_what_is_missing(self):
        self.run_models("opus", more=("--repeats", "2"))
        missing = (REPEATS - 2) * len(TASKS) * 2
        code, err, adapter = self.run_models("opus", calls=missing)
        self.assertEqual((code, len(adapter.calls)), (0, missing), err)
        self.assertTrue(self.rows()["opus"]["eligible"])
        code, err, adapter = self.run_models("opus", calls=0)
        self.assertEqual((code, adapter.calls), (0, []), err)

    def test_a_spent_quota_keeps_the_finished_answers(self):
        total = 0

        def change(*_):
            nonlocal total
            total += 1
            if total > 6:
                raise ProviderLimitError("claude reached its usage limit.")

        code, _, _ = self.run_models("opus", change=change)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.rows()["opus"]["answers"], 3)
        code, err, adapter = self.run_models("opus", calls=CALLS - 6)
        self.assertEqual((code, len(adapter.calls)), (0, CALLS - 6), err)
        row = self.rows()["opus"]
        self.assertEqual((row["answers"], row["score"], row["eligible"]), (SERIES, 1, True))

    def stop_after_first_turn(self):
        """A run of one answer whose quota ends between its two calls."""
        def change(model, task, step, nth):
            if step == 2:
                raise ProviderLimitError("claude reached its usage limit.")

        code, _, adapter = self.run_models("opus", change=change, calls=2, more=ONE)
        self.assertNotEqual(code, 0)
        self.assertEqual([call[5] for call in adapter.calls], [1, 2])

    def test_a_quota_after_the_first_turn_costs_only_the_second(self):
        self.stop_after_first_turn()
        code, _, adapter = self.run_models("opus", calls=0, more=ONE)
        self.assertNotEqual(code, 0)
        self.assertEqual(adapter.calls, [])
        code, err, adapter = self.run_models("opus", calls=1, more=ONE)
        self.assertEqual((code, [call[5] for call in adapter.calls]), (0, [2]), err)
        row = self.rows()["opus"]
        self.assertEqual((row["answers"], row["worst"], row["errors"]), (1, 1, 0))

    def test_another_timeout_is_refused(self):
        self.run_models("opus", more=(*ONE, "--timeout-seconds", "60"))
        before = self.store.read_bytes()
        for more in ((), ("--dry-run",)):
            with self.subTest(more=more):
                code, err, adapter = self.run_models("opus", more=("--timeout-seconds", "61", *more))
                self.assertNotEqual(code, 0)
                self.assertTrue(err)
                self.assertEqual((adapter.calls, self.store.read_bytes()), ([], before))

    def test_damaged_contents_behind_a_valid_header_are_refused(self):
        self.stop_after_first_turn()
        good = json.loads(self.store.read_text())
        key = next(iter(good["reserved"]))
        for damage in ({"records": [{}]}, {"records": [1]}, {"reserved": "x"}, {"reserved": [1]},
                       {"reserved": {key: {}}}, {"reserved": {key: 1}}, {"reserved": {key: {"text": 1, "error": None}}}):
            self.store.write_text(json.dumps({**good, **damage}))
            before = self.store.read_bytes()
            with self.subTest(damage=damage, command="run"):
                code, err, adapter = self.run_models("opus", more=ONE)
                self.assertNotEqual(code, 0)
                self.assertTrue(err)
                self.assertEqual((adapter.calls, self.store.read_bytes()), ([], before))
            for command in (("show", "--json"), ("report",)) if "records" in damage else ():
                with self.subTest(damage=damage, command=command[0]):
                    self.assertNotEqual(self.cli(*command)[0], 0)
                    self.assertEqual(self.store.read_bytes(), before)

    def test_broken_answers_score_nothing(self):
        for text in ("I cannot do this.", "", "[]", "null", '{"inspect": 1, "outcome": {"a": []}}'):
            with self.subTest(text=text):
                self.store.unlink(missing_ok=True)
                code, err, _ = self.run_models("opus", change=lambda *_: text, more=("--task", "review"))
                self.assertEqual(code, 0, err)
                row = self.rows()["opus"]
                self.assertEqual((row["answers"], row["score"], row["worst"]), (REPEATS, 0, 0))

    def test_an_error_of_the_provider_is_counted_and_the_run_goes_on(self):
        def change(model, task, step, nth):
            if (model, task, step, nth) == ("opus", "recovery", 2, 1):
                return RawTrialResponse("", error="timeout")

        _, err, _ = self.run_models("opus", "sonnet", change=change)
        rows = self.rows()
        self.assertEqual((rows["opus"]["errors"], rows["sonnet"]["errors"]), (1, 0), err)
        self.assertEqual(rows["opus"]["worst"], 0)
        self.assertLess(rows["opus"]["score"], rows["sonnet"]["score"])
        self.assertEqual((rows["sonnet"]["answers"], rows["sonnet"]["leader"]), (SERIES, True))

    def test_another_model_leaves_the_saved_answers_alone(self):
        self.run_models("opus")
        before = self.rows()["opus"]
        self.run_models("sonnet")
        rows = self.rows()
        self.assertEqual(set(rows), {"opus", "sonnet"})
        # Only the lead depends on the other models.
        self.assertEqual({**rows["opus"], "leader": None}, {**before, "leader": None})

    def test_a_damaged_results_file_is_refused_and_not_overwritten(self):
        for text in ("{not json", "[]"):
            with self.subTest(text=text):
                self.store.write_text(text)
                code, _, adapter = self.run_models("opus")
                self.assertNotEqual(code, 0)
                self.assertEqual((adapter.calls, self.store.read_text()), ([], text))

    def test_report_names_the_measured_models(self):
        self.run_models("opus", "sonnet")
        before = self.store.read_bytes()
        code, out, err = self.cli("report")
        self.assertEqual(code, 0, err)
        self.assertIn("opus", out)
        self.assertIn("sonnet", out)
        self.assertEqual(self.store.read_bytes(), before)

    def test_wrong_input_calls_nothing(self):
        for args in (("--candidate", "boss=claude:opus:low"), ("--candidate", "chief=opus"), (),
                     ("--candidate", "chief=claude:opus:low", "--task", "missing"),
                     ("--candidate", "chief=claude:opus:low", "--repeats", "0")):
            with self.subTest(args=args):
                adapter = FakeAdapter()
                self.assertNotEqual(self.cli("run", "--max-calls", "999", *args, adapter=adapter)[0], 0)
                self.assertEqual(adapter.calls, [])


if __name__ == "__main__":
    unittest.main()
