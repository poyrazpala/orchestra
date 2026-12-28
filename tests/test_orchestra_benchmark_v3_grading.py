import tests
import json
import unittest

from benchmark.v3 import grading

CASE = {
    "level": 1,
    "brief": "BRIEF: the nightly export fails.",
    "tools": {"log": "SECRET-LOG", "diff": "SECRET-DIFF", "chat": "SECRET-CHAT"},
    "inspect": ["log", "diff"],
    "update": "UPDATE: the disk was replaced.",
    "questions": {
        "outcome": "Which holds? o1) a o2) b o3) c",
        "design": "Which fits? d1) a d2) b d3) c",
        "delegation": "Who does it? g1) a g2) b",
        "verification": "What proves it? v1) a v2) b v3) c",
    },
    "expected": {"outcome": ["o2"], "design": ["d1", "d3"], "delegation": ["g1"], "verification": ["v2"]},
}
ALL = ("outcome", "design", "delegation", "verification")
ZERO = dict.fromkeys(ALL, 0.0)
FIRST = '{"inspect": ["log", "diff"]}'


def answer(**changes):
    return json.dumps({**CASE["expected"], **changes})


class FirstTurnTests(unittest.TestCase):
    def test_first_prompt_has_ids_but_no_evidence_or_questions(self):
        prompt = grading.first_prompt(CASE)
        for text in ("BRIEF", "- log", "- diff", "- chat"):
            self.assertIn(text, prompt)
        for text in ("SECRET", "UPDATE", "Which holds?"):
            self.assertNotIn(text, prompt)

    def test_only_chosen_evidence_is_shown(self):
        prompt = grading.second_prompt(CASE, '{"inspect": ["chat", "log"]}')
        for text in ("BRIEF", "UPDATE", "SECRET-CHAT", "SECRET-LOG", "Which holds?", "exactly the full set"):
            self.assertIn(text, prompt)
        self.assertNotIn("SECRET-DIFF", prompt)

    def test_invalid_selection_leaks_nothing_and_scores_nothing(self):
        for first in (
            '{"inspect": ["log", "diff", "chat"]}',
            '{"inspect": ["log", "log"]}',
            '{"inspect": ["log", "shell"]}',
            '{"inspect": ["log", true]}',
            '{"inspect": [["log"]]}',
            '{"inspect": "log"}',
            '{"inspect": {"log": 1}}',
            '{"inspect": ["log"], "also": ["diff"]}',
            '{"inspect": ["chat"], "inspect": ["log", "diff"]}',
            '```json\n{"inspect": ["log", "diff"]}\n```',
            'Sure: {"inspect": ["log", "diff"]}',
            '{"inspect": ["log", "diff"]} {"inspect": ["chat"]}',
            '{"inspect": ["log", "diff"]',
            '["log", "diff"]',
            "[" * 100000,
            "",
            None,
        ):
            with self.subTest(first=str(first)[:60]):
                self.assertNotIn("SECRET", grading.second_prompt(CASE, first))
                self.assertEqual(grading.grade(CASE, first, answer()), ZERO)

    def test_second_prompt_does_not_depend_on_the_answer_key(self):
        other = {**CASE, "inspect": ["chat", "diff"], "expected": {name: ["x9"] for name in ALL}}
        self.assertEqual(grading.first_prompt(CASE), grading.first_prompt(other))
        self.assertEqual(grading.second_prompt(CASE, FIRST), grading.second_prompt(other, FIRST))


class GradeTests(unittest.TestCase):
    def test_correct_replies_score_full_in_any_order(self):
        first = ' {"inspect": ["diff", "log"]}\n'
        self.assertEqual(grading.grade(CASE, first, answer(design=["d3", "d1"])), dict.fromkeys(ALL, 1.0))

    def test_verification_is_half_tools_and_half_answer(self):
        for first in ('{"inspect": ["log", "chat"]}', '{"inspect": ["log"]}', '{"inspect": []}'):
            with self.subTest(first=first):
                self.assertEqual(grading.grade(CASE, first, answer()), {**dict.fromkeys(ALL, 1.0), "verification": 0.5})
        self.assertEqual(grading.grade(CASE, FIRST, answer(verification=["v1"]))["verification"], 0.5)
        self.assertEqual(grading.grade(CASE, '{"inspect": []}', answer(verification=["v1"]))["verification"], 0.0)

    def test_wrong_answer_only_zeroes_its_own_dimension(self):
        for bad in (["o1"], ["o1", "o2", "o3"], ["o2", "o2"], [], "o2", True, None, 2, {"o2": 1}, ["o2", True], [["o2"]]):
            with self.subTest(bad=bad):
                self.assertEqual(grading.grade(CASE, FIRST, answer(outcome=bad)), {**dict.fromkeys(ALL, 1.0), "outcome": 0.0})

    def test_partial_set_and_marking_every_option_score_nothing(self):
        self.assertEqual(grading.grade(CASE, FIRST, answer(design=["d1"]))["design"], 0.0)
        everything = json.dumps({
            "outcome": ["o1", "o2", "o3"], "design": ["d1", "d2", "d3"],
            "delegation": ["g1", "g2"], "verification": ["v1", "v2", "v3"],
        })
        self.assertEqual(grading.grade(CASE, '{"inspect": []}', everything), ZERO)

    def test_broken_second_reply_scores_nothing(self):
        missing = dict(CASE["expected"])
        del missing["design"]
        for second in (
            json.dumps(missing),
            answer(confidence=1),
            answer()[:-1] + ', "outcome": ["o2"]}',
            answer()[:-1],
            answer(outcome=float("nan")),
            "```json\n" + answer() + "\n```",
            "Answer: " + answer(),
            json.dumps([CASE["expected"]]),
            "null",
            "",
            None,
        ):
            with self.subTest(second=str(second)[:60]):
                self.assertEqual(grading.grade(CASE, FIRST, second), ZERO)


if __name__ == "__main__":
    unittest.main()
