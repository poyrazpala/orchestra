"""Static synthetic benchmark fixtures and strict evaluators for Orchestra."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any


SUITE_VERSION = "2.0"
BENCHMARK_ROLES: tuple[str, ...] = (
    "chief",
    "reasoning",
    "execution",
    "debugging",
    "testing",
)

_FENCE_RE = re.compile(
    r"^\s*```(?:json|text)?\s*\n(.*?)\n\s*```\s*$", re.DOTALL | re.IGNORECASE
)


def rename_role(value: Any, old: str = "chef", new: str = "chief") -> Any:
    """Rename a role and its case ids in saved data. The chief role was once called `chef`."""
    if isinstance(value, dict):
        return {rename_role(key, old, new): rename_role(item, old, new) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [rename_role(item, old, new) for item in value]
    if isinstance(value, str):
        return re.sub(rf"\A{old}(?=_|\Z)", new, value)
    return value


@dataclass(frozen=True, slots=True)
class BenchmarkCase:
    """One static synthetic benchmark fixture with exact JSON or text expectation."""

    case_id: str
    role: str
    prompt: str
    expected: dict[str, Any] | str
    case_sensitive: bool = True


def _strip_fence(raw: str) -> str:
    match = _FENCE_RE.match(raw)
    return match.group(1).strip() if match else raw.strip()


def strict_json_equal(actual: Any, expected: Any) -> bool:
    """Check recursive JSON equality while distinguishing bool from int and float."""
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            strict_json_equal(actual[k], expected[k]) for k in expected
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            strict_json_equal(a, e) for a, e in zip(actual, expected)
        )
    return actual == expected


def evaluate_case(case: BenchmarkCase, response_text: str) -> tuple[bool, str]:
    """Evaluate a raw response string against a benchmark fixture."""
    if not isinstance(response_text, str):
        return False, "response must be a string"
    text = _strip_fence(response_text)
    if isinstance(case.expected, dict):
        if not text:
            return False, "empty JSON response"
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            return False, f"invalid JSON: {exc}"
        if not isinstance(data, dict):
            return False, "JSON root must be an object"
        if strict_json_equal(data, case.expected):
            return True, "ok"
        return False, "JSON mismatch"

    actual = text if case.case_sensitive else text.lower()
    expected = case.expected if case.case_sensitive else case.expected.lower()
    if actual == expected:
        return True, "ok"
    return False, f"expected {case.expected!r}, got {text!r}"


BENCHMARK_CASES: tuple[BenchmarkCase, ...] = (
    # chief (3)
    BenchmarkCase(
        case_id="chief_01_plan_json",
        role="chief",
        prompt=(
            "Build a sequential plan with three tasks: task t1 (testing) depends on e1, "
            "task e1 (execution) depends on r1, and task r1 (reasoning) has no dependencies. "
            "Order the tasks in execution order. "
            'Return ONLY JSON matching this schema: {"tasks":[{"id":"<id>","role":"<role>","depends_on":["<dependency_id>"]}]} '
            "(use an empty list when a task has no dependencies)."
        ),
        expected={
            "tasks": [
                {"id": "r1", "role": "reasoning", "depends_on": []},
                {"id": "e1", "role": "execution", "depends_on": ["r1"]},
                {"id": "t1", "role": "testing", "depends_on": ["e1"]},
            ]
        },
    ),
    BenchmarkCase(
        case_id="chief_02_acceptance_json",
        role="chief",
        prompt=(
            "A code change task must be owned by the execution role; it modifies repository files "
            "and must be verified with tests before acceptance. "
            "Return ONLY a JSON object with string field owner_role and boolean fields needs_write and requires_tests."
        ),
        expected={
            "owner_role": "execution",
            "needs_write": True,
            "requires_tests": True,
        },
    ),
    BenchmarkCase(
        case_id="chief_03_next_role",
        role="chief",
        prompt=(
            "A test fails intermittently and the root cause is unknown. "
            "Reply with ONLY the first worker role: reasoning, execution, debugging, or testing."
        ),
        expected="debugging",
        case_sensitive=False,
    ),
    # reasoning (3)
    BenchmarkCase(
        case_id="reasoning_01_topo_json",
        role="reasoning",
        prompt=(
            "Tasks A,B,C,D with A->B, A->C, B->D, C->D; break ties alphabetically. "
            'Return ONLY JSON: {"order":[...]}'
        ),
        expected={"order": ["A", "B", "C", "D"]},
    ),
    BenchmarkCase(
        case_id="reasoning_02_tradeoff_json",
        role="reasoning",
        prompt=(
            "Option A takes 1 day and keeps compatibility. Option B takes 1 day and breaks callers. "
            "Choose the preferred option ('A' or 'B'), pick one reason_code from "
            "('compat_preserved', 'faster_delivery', 'lower_cost'), and report whether it breaks callers. "
            'Return ONLY JSON matching this schema: {"selected":"<A_or_B>","reason_code":"<reason_code>","breaks_callers":<bool>}.'
        ),
        expected={
            "selected": "A",
            "reason_code": "compat_preserved",
            "breaks_callers": False,
        },
    ),
    BenchmarkCase(
        case_id="reasoning_03_exact_deduction",
        role="reasoning",
        prompt=(
            "If cache is cold, latency is high. If latency is high, alert fires. "
            "Cache is cold. Does alert fire? Reply ONLY 'yes' or 'no'."
        ),
        expected="yes",
        case_sensitive=False,
    ),
    # execution (3)
    BenchmarkCase(
        case_id="execution_01_patch_spec_json",
        role="execution",
        prompt=(
            "Describe renaming get_cfg to load_config in settings.py. "
            "Use action from ('create', 'rename', 'delete', 'modify'). "
            "Return ONLY a JSON object with string fields: file, action, symbol_from, and symbol_to."
        ),
        expected={
            "file": "settings.py",
            "action": "rename",
            "symbol_from": "get_cfg",
            "symbol_to": "load_config",
        },
    ),
    BenchmarkCase(
        case_id="execution_02_config_json",
        role="execution",
        prompt=(
            "Normalize 'timeout_seconds=15; retries=2; enabled=true' into ONLY JSON "
            "with int timeout_seconds, int retries, and bool enabled."
        ),
        expected={"timeout_seconds": 15, "retries": 2, "enabled": True},
    ),
    BenchmarkCase(
        case_id="execution_03_exact_slug",
        role="execution",
        prompt="Convert 'Benchmark Store v1' to lowercase hyphen slug. Reply ONLY the slug.",
        expected="benchmark-store-v1",
    ),
    # debugging (3)
    BenchmarkCase(
        case_id="debugging_01_root_cause_json",
        role="debugging",
        prompt=(
            "Snippet: for i in range(len(items) + 1): total += items[i]. "
            "Diagnose the bug with fault_category from ('null_deref', 'off_by_one', 'type_mismatch', 'race_condition'), "
            "error_type as the built-in Python exception name, and range_delta as the integer change needed on the range upper bound to fix the loop. "
            'Return ONLY JSON matching this schema: {"fault_category":"<category>","error_type":"<exception>","range_delta":<int>}.'
        ),
        expected={
            "fault_category": "off_by_one",
            "error_type": "IndexError",
            "range_delta": -1,
        },
    ),
    BenchmarkCase(
        case_id="debugging_02_boundary_json",
        role="debugging",
        prompt=(
            "average(nums) returns sum(nums) / len(nums). "
            "Identify the boundary list input with the fewest elements that triggers a runtime error, "
            "the built-in Python exception name raised, and whether an input guard is needed. "
            'Return ONLY JSON matching this schema: {"input":[...],"error_type":"<exception>","guard_needed":<bool>}.'
        ),
        expected={
            "input": [],
            "error_type": "ZeroDivisionError",
            "guard_needed": True,
        },
    ),
    BenchmarkCase(
        case_id="debugging_03_error_type",
        role="debugging",
        prompt="What built-in exception does `{'a': 1}['b']` raise? Reply ONLY the exception name.",
        expected="KeyError",
    ),
    # testing (3)
    BenchmarkCase(
        case_id="testing_01_case_matrix_json",
        role="testing",
        prompt=(
            "Valid port numbers are integers from 1 to 65535 inclusive. "
            "Evaluate these test cases in order: "
            "name='min' with input='1', name='zero' with input='0', and name='high' with input='70000'. "
            'Return ONLY JSON matching this schema: {"cases":[{"name":"<name>","input":"<input>","expected_valid":<bool>}]}.'
        ),
        expected={
            "cases": [
                {"name": "min", "input": "1", "expected_valid": True},
                {"name": "zero", "input": "0", "expected_valid": False},
                {"name": "high", "input": "70000", "expected_valid": False},
            ]
        },
    ),
    BenchmarkCase(
        case_id="testing_02_regression_json",
        role="testing",
        prompt=(
            "Policy: unverified zero tokens must be treated as unknown, and a role candidate requires "
            "at least 2 of 3 passing fixtures to qualify. "
            "Choose target_behavior from ('verified_zero_accepted', 'unverified_zero_ignored', 'all_zero_rejected'), "
            "set boolean treat_as_unknown, and set integer min_pass. "
            "Return ONLY a JSON object with fields target_behavior, treat_as_unknown, and min_pass."
        ),
        expected={
            "target_behavior": "unverified_zero_ignored",
            "treat_as_unknown": True,
            "min_pass": 2,
        },
    ),
    BenchmarkCase(
        case_id="testing_03_coverage_gap",
        role="testing",
        prompt=(
            "Tests for parse_csv only cover 'a,b,c' and 'single'. "
            "Which edge case label is missing: 'empty_input', 'happy_path', or 'normal_row'? "
            "Reply ONLY the label."
        ),
        expected="empty_input",
    ),
)

_CASES_BY_ROLE: dict[str, tuple[BenchmarkCase, ...]] = {
    role: tuple(case for case in BENCHMARK_CASES if case.role == role)
    for role in BENCHMARK_ROLES
}


def get_cases_for_role(role: str) -> tuple[BenchmarkCase, ...]:
    """Return the fixed synthetic benchmark fixtures for one role."""
    if role not in _CASES_BY_ROLE:
        raise ValueError(f"Unknown benchmark role: {role!r}.")
    return _CASES_BY_ROLE[role]


def get_all_cases() -> dict[str, tuple[BenchmarkCase, ...]]:
    """Return all synthetic benchmark fixtures grouped by role."""
    return dict(_CASES_BY_ROLE)


def list_case_ids(role: str | None = None) -> tuple[str, ...]:
    """Return ordered case IDs, optionally filtered by role."""
    cases = BENCHMARK_CASES if role is None else get_cases_for_role(role)
    return tuple(case.case_id for case in cases)
