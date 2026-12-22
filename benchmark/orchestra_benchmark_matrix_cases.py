"""Additional synthetic fixtures reserved for the matrix finalists."""

from .orchestra_benchmark_cases import BenchmarkCase


_FINAL_CASES = {
    "chief": (
        (
            "Tasks A and B can start immediately. C requires A. D requires A and B. "
            "E requires C and D. Run all available tasks in each wave without waiting for "
            'the next wave. Return only JSON {"waves":[["id"]]} with IDs alphabetized within each wave.',
            {"waves": [["A", "B"], ["C", "D"], ["E"]]},
        ),
        (
            "The release needs both a passing test and an approval. The test initially "
            "failed, then passed after a fix. Approval was granted for the original build "
            "and is invalidated by every fix. Return only JSON with boolean fields "
            "test_passed, approval_valid, and can_release.",
            {"test_passed": True, "approval_valid": False, "can_release": False},
        ),
        (
            "A, B and C have durations 4, 3 and 2 minutes. B starts only after A. C has no "
            "dependencies. Two workers are always available. Start tasks as early as possible. "
            "Return only JSON with integer fields finish_minutes and c_start_minutes.",
            {"finish_minutes": 7, "c_start_minutes": 0},
        ),
    ),
    "reasoning": (
        (
            "Of 80 items, 44 passed test A, 32 passed test B, and 18 passed both. "
            "Return only JSON with integer fields exactly_one and neither.",
            {"exactly_one": 40, "neither": 22},
        ),
        (
            "A shop takes 25% off a 120-dollar item, then applies a coupon for 10 dollars "
            "off, then adds a 5% tax. Return only JSON with integer field total_cents.",
            {"total_cents": 8400},
        ),
        (
            "A, B, C and D finish in distinct positions 1 through 4. A finishes before B, "
            "D immediately follows A, and C finishes third. Return only JSON with field order "
            "containing the four IDs in finish order.",
            {"order": ["A", "D", "C", "B"]},
        ),
    ),
    "execution": (
        (
            "Split a comma-separated string into fields, trim whitespace, drop empty fields, "
            "and keep the first occurrence of each value with case-sensitive equality. "
            "Apply this to 'ac, AC, , ac, bc , AC,bc, ca'. "
            "Return only JSON with field values containing the resulting list.",
            {"values": ["ac", "AC", "bc", "ca"]},
        ),
        (
            "Merge inclusive integer intervals, including adjacent intervals, then sort the result "
            "by start. Input: [[8,10],[1,3],[4,5],[9,11],[13,13]]. "
            "Return only JSON with field intervals containing the merged intervals.",
            {"intervals": [[1, 5], [8, 11], [13, 13]]},
        ),
        (
            "Apply operations to inventory starting with A=3 and B=1. Subtract 2 from A, "
            "add 4 to B, subtract 3 from B, and add 1 to new item C. Exclude items with zero "
            "quantity. Return only a JSON object mapping each item to its final quantity.",
            {"A": 1, "B": 2, "C": 1},
        ),
    ),
    "debugging": (
        (
            "A cache uses only the requested path as a key. Requests for /home in locale en "
            "return English, and the next request for /home in locale tr also returns English. "
            "Assume all other inputs are fixed. Return only JSON with field key_fields "
            "containing the smallest correct ordered list from [path, locale, user].",
            {"key_fields": ["path", "locale"]},
        ),
        (
            "Python: def add(x, acc=[]): acc.append(x); return list(acc). "
            "Execute add(2), then add(3), then add(4, []), then add(5). "
            "Return only JSON with field results containing the four returned lists.",
            {"results": [[2], [2, 3], [4], [2, 3, 5]]},
        ),
        (
            "A half-open interval [start,end) should contain 3 and 4, and exclude 5, "
            "when start=3 and end=5. A bug uses start < x <= end. "
            "Return only JSON with integer fields wrongly_excluded and wrongly_included "
            "for that input interval.",
            {"wrongly_excluded": 3, "wrongly_included": 5},
        ),
    ),
    "testing": (
        (
            "An API accepts inclusive integers 10 through 20. Choose exactly four integers to "
            "test the two valid boundaries and the closest invalid value outside each. "
            "Return only JSON with ascending arrays accepted and rejected.",
            {"accepted": [10, 20], "rejected": [9, 21]},
        ),
        (
            "A verifier should reject empty strings and accept either one digit or two digits. "
            'A bug accepts exactly one digit. From the ordered candidate list ["", "7", "42", "123"], '
            "return only JSON with field distinguishing containing all inputs whose outcomes differ.",
            {"distinguishing": ["42"]},
        ),
        (
            "State is initially 0. ADD increments, RESET sets state to zero, and GET returns "
            "the current state without changing it. Execute ADD, GET, ADD, GET, RESET, GET, GET. "
            "Return only JSON with field observations containing all GET results in order.",
            {"observations": [1, 2, 0, 0]},
        ),
    ),
}


def get_final_cases(role: str) -> tuple[BenchmarkCase, ...]:
    return tuple(
        BenchmarkCase(f"{role}_matrix_final_{index}", role, prompt, expected)
        for index, (prompt, expected) in enumerate(_FINAL_CASES[role], start=1)
    )
