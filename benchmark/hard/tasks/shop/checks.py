"""Hidden checks. They run in the sandbox beside the answer and a right program (`ref_...`)."""

# ruff: noqa
import random
from shop import plan

CASES = {  # seed: (jobs, workers, end of the best known plan)
    11: (30, 4, 152),
    12: (40, 5, 302),
    13: (50, 5, 333),
    14: (60, 6, 278),
    15: (75, 6, 383),
    16: (100, 8, 306),
}
ends = {}


def case(seed):
    count, workers, _ = CASES[seed]
    r, jobs = random.Random(seed), {}
    names, staff = [f"J{n}" for n in range(count)], [f"P{n}" for n in range(workers)]
    for n, name in enumerate(names):
        near = names[max(0, n - workers - 3) : n]
        needs = tuple(sorted(r.sample(near, min(len(near), r.choice((0, 1, 1, 1, 2))))))
        work = r.randint(5, 40)
        some = sorted(r.sample(staff, r.randint(2, 4)))
        jobs[name] = needs, {worker: max(1, round(work * r.uniform(0.7, 1.7))) for worker in some}
    return jobs


def end_of(jobs, made):
    """When the plan ends. An error if it breaks a rule."""
    assert made.keys() == jobs.keys()
    ready, busy = {}, {}
    for name, (worker, start) in made.items():
        assert type(start) is int and start >= 0
        ready[name] = start + jobs[name][1][worker]
        busy.setdefault(worker, []).append((start, ready[name]))
    for name, (needs, _) in jobs.items():
        for need in needs:
            assert made[name][1] >= ready[need] + 2 * (made[need][0] != made[name][0])
    for times in busy.values():
        times.sort()
        assert all(end <= start for (_, end), (start, _) in zip(times, times[1:]))
    return max(ready.values())


def reach(seed, percent):
    if seed not in ends:
        ends[seed] = float("inf")  # stays if plan() takes too long
        ends[seed] = end_of(case(seed), plan(case(seed)))
    assert ends[seed] <= CASES[seed][2] * (1 + percent / 100)


def check_case_11_valid():
    reach(11, 1000)


def check_case_11_15():
    reach(11, 15)


def check_case_11_5():
    reach(11, 5)


def check_case_11_1_5():
    reach(11, 1.5)


def check_case_12_valid():
    reach(12, 1000)


def check_case_12_15():
    reach(12, 15)


def check_case_12_5():
    reach(12, 5)


def check_case_12_1_5():
    reach(12, 1.5)


def check_case_13_valid():
    reach(13, 1000)


def check_case_13_15():
    reach(13, 15)


def check_case_13_5():
    reach(13, 5)


def check_case_13_1_5():
    reach(13, 1.5)


def check_case_14_valid():
    reach(14, 1000)


def check_case_14_15():
    reach(14, 15)


def check_case_14_5():
    reach(14, 5)


def check_case_14_1_5():
    reach(14, 1.5)


def check_case_15_valid():
    reach(15, 1000)


def check_case_15_15():
    reach(15, 15)


def check_case_15_5():
    reach(15, 5)


def check_case_15_1_5():
    reach(15, 1.5)


def check_case_16_valid():
    reach(16, 1000)


def check_case_16_15():
    reach(16, 15)


def check_case_16_5():
    reach(16, 5)


def check_case_16_1_5():
    reach(16, 1.5)
