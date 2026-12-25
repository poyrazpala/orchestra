"""Hidden checks. They run in the sandbox beside the answer and a right program (`ref_...`)."""

# ruff: noqa
from sandbox_tools import raises

import random
from jobqueue import JobQueue
import ref_jobqueue as R


def q(**k):
    return JobQueue(**k)


def check_backoff():
    x = q(max_attempts=9, max_delay=35)
    x.add("a")
    now = 0
    for wait in (10, 20, 35, 35):
        assert x.claim("w", now) == "a" and x.fail("a", "w", now)
        assert x.claim("w", now + wait - 1) is None
        now += wait


def check_not_held_up():
    x = q()
    x.add("a", 5)
    x.add("b")
    x.claim("w", 0)
    x.fail("a", "w", 0)
    assert x.claim("w", 1) == "b"


def check_lease_edge():
    x = q()
    x.add("a")
    x.claim("w", 0, 60)
    assert x.complete("a", "w", 60) is False and x.claim("v", 60) == "a"


def check_place_after_retry():
    x = q()
    x.add("a")
    x.add("b")
    x.claim("w", 0)
    x.fail("a", "w", 0)
    assert x.claim("w", 10) == "a"


def check_place_after_lease():
    x = q()
    x.add("a")
    x.add("b")
    x.claim("w", 0, 5)
    assert x.claim("w", 5) == "a"


def check_no_delay_after_lease():
    x = q()
    x.add("a")
    x.claim("w", 0)
    x.fail("a", "w", 0)
    assert x.claim("w", 10, 5) == "a" and x.claim("w", 15) == "a"


def check_dead_chain():
    x = q(max_attempts=1)
    x.add("c", 0, ["b"])
    x.add("b", 0, ["a"])
    x.add("a")
    x.claim("w", 0)
    x.fail("a", "w", 0)
    assert x.counts(0) == {"waiting": 0, "running": 0, "done": 0, "dead": 3}


def check_dead_on_add():
    x = q(max_attempts=1)
    x.add("a")
    x.claim("w", 0)
    x.fail("a", "w", 0)
    x.add("c", 0, ["b"])
    x.add("b", 0, ["a"])
    assert x.counts(0)["dead"] == 3


def check_owner():
    x = q()
    x.add("a")
    x.claim("w", 0, 5)
    assert x.claim("v", 6) == "a"
    assert (
        x.complete("a", "w", 7) is False
        and x.fail("a", "w", 7) is False
        and x.extend("a", "w", 7) is False
        and x.complete("a", "v", 7) is True
    )


def check_extend():
    x = q()
    x.add("a")
    x.claim("w", 0, 60)
    assert x.extend("a", "w", 10, 60)
    assert x.complete("a", "w", 70) is False
    x = q()
    x.add("a")
    x.claim("w", 0, 60)
    assert x.extend("a", "w", 10, 5)
    assert x.complete("a", "w", 59) is True


def check_circles():
    x = q()
    raises(ValueError, lambda: x.add("a", 0, ["a"]))
    x.add("a", 0, ["b"])
    raises(ValueError, lambda: x.add("b", 0, ["a"]))
    x.add("c", 0, ["a"])
    raises(ValueError, lambda: x.add("b", 0, ["z", "c"]))
    x.add("b")
    assert x.counts(0)["waiting"] == 3 and x.claim("w", 0) == "b"


def same(seed, steps):
    r = random.Random(seed)
    k = dict(max_attempts=r.randint(1, 4), base_delay=r.randint(1, 5), max_delay=r.randint(4, 20))
    a, b, now = JobQueue(**k), R.JobQueue(**k), 0
    for _ in range(steps):
        now += r.choice((0, 1, 1, 3))
        x = r.random()
        j, w = r.choice("abcdefghij"), r.choice("vw")
        if x < 0.35:
            call = ("add", j, r.randint(0, 2), tuple(r.sample("abcdefghij", r.choice((0, 0, 1, 2)))))
        elif x < 0.65:
            call = ("claim", w, now, r.randint(1, 8))
        elif x < 0.75:
            call = ("complete", j, w, now)
        elif x < 0.9:
            call = ("fail", j, w, now)
        else:
            call = ("extend", j, w, now, r.randint(1, 8))
        got = []
        for y in (a, b):
            try:
                got.append(getattr(y, call[0])(*call[1:]))
            except ValueError:
                got.append("error")
        assert got[0] == got[1], call
        assert a.counts(now) == b.counts(now), call


def check_random_short():
    [same(i, 20) for i in range(150)]


def check_random_long():
    [same(i, 150) for i in range(500, 600)]
