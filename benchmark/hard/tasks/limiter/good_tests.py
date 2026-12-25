"""Tests that reject every wrong program. They show that the task can be solved."""

from limiter import Limiter


def bad(f, *a):
    try:
        f(*a)
    except ValueError:
        return
    raise AssertionError


def test_edge():
    l = Limiter(3, 10)
    assert (
        l.allow("a", 0, 3)
        and not l.allow("a", 9)
        and l.allow("a", 10, 2)
        and l.used("a") == 2
        and l.allow("a", 10)
        and not l.allow("a", 10)
    )


def test_refused():
    l = Limiter(3, 10)
    l.allow("a", 0, 2)
    assert not l.allow("a", 1, 2) and l.used("a") == 2 and l.allow("a", 1, 1)


def test_zero():
    l = Limiter(1, 10)
    assert l.allow("a", 0, 0) and l.used("a") == 0 and l.allow("a", 0) and l.allow("a", 0, 0)


def test_back():
    l = Limiter(2, 10)
    l.allow("a", 5)
    assert l.allow("a", 1) and not l.allow("a", 14)
    assert l.allow("b", 1, 2) and l.allow("b", 11, 2) and l.allow("a", 15, 2)


def test_refused_now():
    l = Limiter(1, 10)
    l.allow("a", 0)
    assert not l.allow("a", 8)
    assert l.wait("a", 3) == 2


def test_wait():
    l = Limiter(4, 10)
    l.allow("a", 0, 1)
    l.allow("a", 3, 2)
    l.allow("a", 5, 1)
    assert l.wait("a", 6, 1) == 4 and l.wait("a", 6, 2) == 7 and l.wait("a", 6, 4) == 9 and l.used("a") == 4
    assert l.wait("a", 2, 1) == 4 and l.wait("a", 12, 1) == 0 and l.used("a") == 3 and l.wait("a", 0, 2) == 1


def test_errors():
    l = Limiter(2, 10)
    l.allow("a", 0, 2)
    bad(l.allow, "a", 50, 3)
    bad(l.wait, "a", 50, -1)
    bad(l.allow, "a", 0, -1)
    bad(l.wait, "a", 0, 3)
    assert l.used("a") == 2 and not l.allow("a", 1)


def test_reset():
    l = Limiter(2, 10)
    l.allow("a", 5, 2)
    l.allow("b", 5, 2)
    l.reset("a")
    assert l.used("a") == 0 and l.used("b") == 2 and l.used("c") == 0
    l.allow("a", 0, 2)
    assert not l.allow("a", 12) and l.allow("a", 15)
