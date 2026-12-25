"""Tests that reject every wrong program. They show that the task can be solved."""

from share import share


def bad(*a):
    try:
        share(*a)
    except ValueError:
        return
    raise AssertionError


def test_plain():
    assert share(10, [("b", 1, None), ("a", 1, None), ("c", 1, None)]) == {"b": 4, "a": 3, "c": 3}


def test_two_missing():
    assert share(5, [("a", 1, None), ("b", 1, None), ("c", 1, None)]) == {"a": 2, "b": 2, "c": 1}


def test_order():
    assert list(share(3, [("b", 1, None), ("z", 0, None), ("a", 1, None)]).items()) == [
        ("b", 2),
        ("z", 0),
        ("a", 1),
    ]


def test_smaller_weight():
    assert share(2, [("a", 3, None), ("b", 1, None)]) == {"a": 1, "b": 1} and share(
        6, [("a", 3, None), ("b", 1, None)]
    ) == {"a": 4, "b": 2}


def test_remainder():
    assert share(10, [("a", 1, None), ("b", 5, None), ("c", 1, None)]) == {"a": 2, "b": 7, "c": 1}


def test_remainder_two():
    assert share(5, [("a", 1, None), ("b", 3, None), ("c", 3, None)]) == {"a": 1, "b": 2, "c": 2} and share(
        4, [("a", 2, None), ("b", 5, None)]
    ) == {"a": 1, "b": 3}


def test_fraction_cap():
    assert share(10, [("a", 1, 3), ("b", 1, None), ("c", 1, None)]) == {"a": 3, "b": 4, "c": 3}


def test_fraction_cap_two():
    assert share(11, [("a", 2, 7), ("b", 1, None)]) == {"a": 7, "b": 4} and share(
        23, [("a", 5, 9), ("b", 4, None), ("c", 3, None)]
    ) == {"a": 9, "b": 8, "c": 6}


def test_all_over_at_once():
    assert share(100, [("a", 50, 10), ("b", 30, 29), ("c", 20, None)]) == {
        "a": 10,
        "b": 29,
        "c": 61,
    } and share(20, [("a", 1, 1), ("b", 1, 6), ("c", 1, None)]) == {"a": 1, "b": 6, "c": 13}


def test_rounds():
    assert share(30, [("a", 1, 2), ("b", 1, 12), ("c", 1, None)]) == {"a": 2, "b": 12, "c": 16}


def test_reached_cap():
    assert share(3, [("a", 1, 1), ("b", 1, None)]) == {"a": 1, "b": 2}


def test_cap_zero():
    assert share(5, [("a", 1, 0), ("b", 1, None)]) == {"a": 0, "b": 5}


def test_zero():
    assert (
        share(0, [("a", 0, None)]) == {"a": 0} and share(0, []) == {} and share(0, [("a", 1, 0)]) == {"a": 0}
    )


def test_left():
    bad(5, [("a", 1, 4)])
    bad(1, [])
    bad(1, [("a", 0, None)])


def test_errors():
    bad(1, [("a", 1, None), ("a", 1, None)])
    bad(-1, [("a", 1, None)])
    bad(1, [("a", -1, None), ("b", 2, None)])
    bad(1, [("a", 1, -1), ("b", 1, None)])
