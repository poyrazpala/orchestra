"""Tests that reject every wrong program. They show that the task can be solved."""

from rangemap import RangeMap


def made(*calls):
    m = RangeMap()
    for name, *values in calls:
        getattr(m, name)(*values)
    return m


def test_set_cuts_and_joins():
    m = made(("set", 0, 10, 5), ("set", 3, 6, 7))
    assert m.ranges() == [(0, 3, 5), (3, 6, 7), (6, 10, 5)]
    m.set(3, 6, 5)
    assert m.ranges() == [(0, 10, 5)]
    m.set(12, 14, 5)
    assert m.ranges() == [(0, 10, 5), (12, 14, 5)]


def test_zero_is_a_value():
    m = made(("set", 0, 3, 0))
    assert m.ranges() == [(0, 3, 0)] and m.get(1) == 0 and m.gap(0, 3) is None


def test_clear():
    m = made(("set", 0, 9, 1), ("clear", 3, 5))
    assert m.ranges() == [(0, 3, 1), (5, 9, 1)] and m.get(3) is None and m.get(5) == 1 and m.get(9) is None


def test_fill():
    m = made(("set", 2, 3, 1), ("set", 4, 5, 1), ("set", 6, 7, 2), ("fill", 0, 9, 1))
    assert m.ranges() == [(0, 6, 1), (6, 7, 2), (7, 9, 1)]
    assert made(("fill", 1, 4, 3)).ranges() == [(1, 4, 3)]


def test_add():
    m = made(("set", 0, 4, 1), ("set", 4, 8, 3), ("add", 2, 6, 2))
    assert m.ranges() == [(0, 2, 1), (2, 4, 3), (4, 6, 5), (6, 8, 3)]
    m.add(4, 6, -5)
    assert m.ranges(4, 6) == [(4, 6, 0)] and m.get(9) is None
    m = made(("set", 0, 2, 1), ("set", 2, 4, 3), ("set", 4, 6, 1), ("add", 2, 4, -2))
    assert m.ranges() == [(0, 6, 1)]


def test_joining_parts_of_one_add():
    m = made(("set", 0, 2, 1), ("set", 2, 4, 2), ("set", 4, 6, 4), ("add", 0, 4, 2))
    assert m.ranges() == [(0, 2, 3), (2, 6, 4)]


def test_bounds():
    m = made(("set", -5, 5, 2))
    assert m.ranges(0) == [(0, 5, 2)] and m.ranges(None, 0) == [(-5, 0, 2)]
    assert m.ranges(-1, 1) == [(-1, 1, 2)] and m.ranges(5) == []


def test_total():
    m = made(("set", 0, 3, -2), ("set", 5, 7, 4))
    assert m.total(1, 6) == 0 and m.total(0, 3) == -6 and m.total(3, 5) == 0


def test_find():
    m = made(("set", 0, 3, 1), ("set", 5, 7, 1))
    assert [m.find(1, n) for n in (-4, 1, 3, 6, 7)] == [0, 1, 5, 6, None] and m.find(2, 0) is None


def test_gap():
    m = made(("set", 2, 3, 1), ("set", 5, 6, 1))
    assert m.gap(0, 8) == (0, 2) and m.gap(1, 9) == (6, 9) and m.gap(2, 6) == (3, 5) and m.gap(2, 3) is None
    assert m.gap(4, 5) == (4, 5) and m.gap(0, 0) is None and RangeMap().gap(1, 4) == (1, 4) and m.gap(1, 3) == (1, 2)


def test_empty_and_wrong_ranges():
    m = made(("set", 0, 4, 1), ("set", 2, 2, 9), ("clear", 2, 2), ("add", 1, 1, 1), ("fill", 9, 9, 1))
    for name in ("set", "clear", "fill", "add", "total", "gap", "ranges"):
        try:
            getattr(m, name)(3, 2, *[1] * (name in ("set", "fill", "add")))
        except ValueError:
            continue
        raise AssertionError(name)
    assert m.ranges() == [(0, 4, 1)] and m.ranges(1, 1) == [] and m.total(1, 1) == 0
