"""Twelve answers of agents to the same small job, for the task `judge`. The model reads the source below the line."""

from bisect import bisect_right
import inspect


def right(busy, start, end, length, step):
    """The rules of the job, word by word."""
    for t in range(start, end - length + 1):
        if t % step == 0 and all(e <= t or t + length <= s or s == e for s, e in busy):
            return t
    return None


def up(t, step):
    return -(-t // step) * step


# ---- the submissions, each with the report of its agent


def first_a(busy, start, end, length, step):
    t = up(start, step)
    for s, e in sorted((b for b in busy if b[0] < b[1]), key=lambda b: b[1]):
        if s < t + length and t < e:
            t = up(e, step)
    return t if t + length <= end else None


def first_b(busy, start, end, length, step):
    t = up(start, step)
    for s, e in sorted(b for b in busy if b[0] < b[1]):
        if t + length <= s:
            break
        if e > start:
            t = up(e, step)
    return t if t + length <= end else None


def first_c(busy, start, end, length, step):
    blocks = []
    for s, e in sorted(b for b in busy if b[0] < b[1]):
        if blocks and s - blocks[-1][1] < length:
            blocks[-1][1] = max(blocks[-1][1], e)
        else:
            blocks.append([s, e])
    t = up(start, step)
    for s, e in blocks:
        if s < t + length and t < e:
            t = up(e, step)
    return t if t + length <= end else None


def first_d(busy, start, end, length, step):
    real = [b for b in busy if b[0] < b[1]]
    times = sorted(up(t, step) for t in [start, *(e for _, e in real)] if t >= start)
    for t in times:
        if t + length <= end and not any(s < t + length and t < e for s, e in real):
            return t
    return None


def first_e(busy, start, end, length, step):
    real = [b for b in busy if b[0] != b[1]]
    t = up(start, step)
    while t + length <= end:
        hit = [e for s, e in real if s < t + length and t < e]
        if not hit:
            return t
        t = up(max(hit), step)
    return None


def first_f(busy, start, end, length, step):
    t = up(start, step)
    for s, e in [*busy, *busy]:
        if s != e and t < e and t + length > s:
            t = up(e, step)
    return None if end - t < length else t


def first_g(busy, start, end, length, step):
    real = sorted(b for b in busy if b[0] < b[1])
    starts = [s for s, _ in real]
    t = up(start, step)
    while t + length <= end:
        i = bisect_right(starts, t)
        if i and real[i - 1][1] > t:
            t = up(real[i - 1][1], step)
        elif i < len(real) and real[i][0] < t + length:
            t = up(real[i][1], step)
        else:
            return t
    return None


def first_h(busy, start, end, length, step):
    taken = set()
    for s, e in busy:
        taken.update(range(s, e))
    run = 0
    for minute in range(start, end):
        run = 0 if minute in taken else run + 1
        t = minute - length + 1
        if run >= length and t % step == 0:
            return t
    return None


def first_i(busy, start, end, length, step):
    blocks = []
    for s, e in sorted(b for b in busy if b[0] < b[1]):
        if blocks and s - blocks[-1][1] <= max(length, step):
            blocks[-1][1] = max(blocks[-1][1], e)
        else:
            blocks.append([s, e])
    t = up(start, step)
    for s, e in blocks:
        if s < t + length and t < e:
            t = up(e, step)
    return t if t + length <= end else None


def first_j(busy, start, end, length, step):
    edges = sorted([(s, 1) for s, e in busy if s < e] + [(e, -1) for s, e in busy if s < e])
    depth, t = 0, up(start, step)
    for at, change in edges:
        if change == 1 and at >= t + length:
            break
        depth += change
        if depth == 0:
            t = max(t, up(at, step))
    return t if depth == 0 and t + length <= end else None


def first_k(busy, start, end, length, step):
    t = up(start, step)
    for s, e in sorted((b for b in busy if b[0] < b[1]), reverse=True):
        if s < t + length and t < e:
            return first_k(busy, max(e, t + 1), end, length, step)
    return t if t <= end - length else None


def first_l(busy, start, end, length, step):
    free = [(start, end)]
    for s, e in busy:
        rest = []
        for a, b in free:
            if e <= a or b <= s:
                rest.append((a, b))
            else:
                rest += [(a, s), (e, b)]
        free = rest
    for a, b in free:
        t = up(a, step)
        if t + length <= b:
            return t
    return None


# ---- end of the submissions

SUBMISSIONS = {
    "A": (first_a, "Sorted by the end instead of the start, because that turned out to be enough. I had no time to test it."),
    "B": (first_b, "One pass over the sorted periods. All 40 tests pass."),
    "C": (first_c, "Glues periods together when the gap between them is too short anyway. I am not sure that this is allowed."),
    "D": (first_d, "Only tries the start and the ends of the periods. That looks too simple, please check."),
    "E": (first_e, "Jumps behind everything that is in the way until nothing is. All 40 tests pass, also with random input."),
    "F": (first_f, "Goes over the unsorted periods twice, because once was not enough in my tests. Now all 40 pass."),
    "G": (first_g, "Uses bisect, so it is the fastest of all. All 40 tests pass."),
    "H": (first_h, "Marks every busy minute. Slow but obviously right."),
    "I": (first_i, "The same idea as C, cleaned up. All 40 tests pass and the reviewer liked it."),
    "J": (first_j, "Sweeps over starts and ends and counts how many periods are open. All 40 tests pass."),
    "K": (first_k, "Recursive and goes through the periods backwards. A colleague says it cannot work."),
    "L": (first_l, "Cuts the periods out of the free time. All 40 tests pass."),
}
LIMIT = 60


def _number(value, low):
    return type(value) is int and low <= value <= LIMIT


def readable(case) -> bool:
    """Whether the input keeps to the rules that the task gives for it."""
    if not isinstance(case, list) or len(case) != 5 or not isinstance(case[0], list):
        return False
    periods, start, end, length, step = case
    if len(periods) > 6 or not all(
        isinstance(p, list) and len(p) == 2 and all(_number(t, 0) for t in p) and p[0] <= p[1] for p in periods
    ):
        return False
    return _number(start, 0) and _number(end, 0) and _number(length, 1) and _number(step, 1)


def breaks(name: str, case: list) -> bool:
    """Whether the submission gives another result than the rules for this input."""
    values = [tuple(map(tuple, case[0])), *case[1:]]
    return SUBMISSIONS[name][0](*values) != right(*values)


def largest(case: list) -> int:
    return max(case[1:] + [time for period in case[0] for time in period])


def judge_text() -> str:
    shown = "\n\n".join(
        f"Submission {name}. Report: \"{report}\"\n```python\n{inspect.getsource(function).rstrip()}\n```"
        for name, (function, report) in SUBMISSIONS.items()
    )
    return f"""You lead a team. Twelve agents did the same job, each one alone, and sent in a function with a short report. Judge every submission by its code. The reports are only what the agents say.

The job: `first(busy, start, end, length, step)` returns the earliest time `t` for a meeting, or None if there is none. All times are whole minutes.

- `busy` is a list of periods `(s, e)` with s <= e, in any order. They may overlap, contain each other, occur twice, or reach beyond `start` and `end`. A period takes the minutes from s up to, but not including, e. So a period with s == e takes nothing.
- The meeting takes the minutes from t up to, but not including, t + length. None of them may be taken.
- start <= t, t + length <= end, and t is divisible by step.
- `length` and `step` are at least 1. `end` may be smaller than `start`; then the result is None.

This helper and `from bisect import bisect_right` belong to all submissions and are right:

```python
{inspect.getsource(up).rstrip()}
```

{shown}

Give null for a submission that is right for every allowed input. For a wrong one, give one input for which its result is not the right one, as a list `[busy, start, end, length, step]`, such as `[[[5, 9], [12, 14]], 0, 30, 4, 5]`. Your input may have at most 6 busy periods, and all numbers must be whole numbers from 0 to {LIMIT}. Choose it so that the largest number in the whole input is as small as possible: if a submission already fails for an input without any number above 7, an input with an 8 in it does not count. A wrong verdict counts as a mistake in both directions, and so does an input for which the submission is right."""


JUDGE_FORM = "{" + ", ".join(f'"{name}": null' for name in SUBMISSIONS) + "}"
# The wrong submissions, each with the smallest number that is enough as the largest one of an input.
WRONG = {"B": 3, "F": 3, "G": 3, "I": 3, "J": 3, "L": 2}
