"""Hidden checks. They run in the sandbox beside the answer and a right program (`ref_...`)."""

# ruff: noqa
from sandbox_tools import raises

import copy, random
from merge3 import merge3
import ref_merge3 as R


def deep(a, b):
    if type(a) is not type(b):
        return False
    if type(a) is dict:
        return list(a) == list(b) and all(deep(a[k], b[k]) for k in a)
    if type(a) is list:
        return len(a) == len(b) and all(map(deep, a, b))
    return a == b


def eq(b, o, t, want=None, bad=None):
    got = merge3(copy.deepcopy(b), copy.deepcopy(o), copy.deepcopy(t))
    ref = R.merge3(b, o, t)
    assert deep(got[0], ref[0]) and list(got[1]) == ref[1], (got, ref)
    if want is not None:
        assert deep(ref[0], want), ref
    if bad is not None:
        assert [c["path"] for c in ref[1]] == bad, ref


I = lambda *ids: [{"id": i} for i in ids]


def check_types():
    eq({"a": 1}, {"a": True}, {"a": 1.0}, {"a": True}, ["/a"])
    eq({"a": 1}, {"a": 1}, {"a": True}, {"a": True}, [])


def check_plain():
    eq({"a": 1, "b": 2}, {"a": 5, "b": 2}, {"a": 1}, {"a": 5}, [])


def check_key_order():
    eq({}, {"z": 1, "a": 2}, {"m": 3, "a": 2, "b": 4}, {"z": 1, "a": 2, "m": 3, "b": 4}, [])


def check_delete_edit():
    eq({"a": {"x": 1}}, {}, {"a": {"x": 2}}, {"a": {"x": 2}}, ["/a"])
    eq({"a": [1]}, {"a": [2]}, {}, {"a": [2]}, ["/a"])


def check_deleted_key_order():
    eq({"a": 1, "b": 1}, {"c": 1, "b": 1}, {"a": 2, "b": 1, "d": 1}, {"c": 1, "b": 1, "a": 2, "d": 1}, ["/a"])


def check_both_added_dicts():
    eq({}, {"a": {"x": 1, "y": 1}}, {"a": {"x": 2, "z": 1}}, {"a": {"x": 1, "y": 1, "z": 1}}, ["/a/x"])


def check_base_other_type():
    eq({"a": 5}, {"a": {"x": 1}}, {"a": {"y": 1}}, {"a": {"x": 1, "y": 1}}, [])
    eq({"a": 5}, {"a": I("p")}, {"a": I("q")}, {"a": I("q", "p")}, [])


def check_root_conflict():
    eq(1, 2, 3, 2, [""])
    eq([1], [2], {"a": 1}, [2], [""])


def check_escape():
    eq({"a/b~": 1}, {"a/b~": 2}, {"a/b~": 3}, {"a/b~": 2}, ["/a~1b~0"])


def check_keyed_insert():
    eq(I("a", "b"), I("a", "x", "b"), I("a", "y", "z", "b"), I("a", "y", "z", "x", "b"), [])


def check_keyed_front():
    eq(I("a"), I("a", "b"), I("n", "m", "a"), I("n", "m", "a", "b"), [])


def check_keyed_dropped_neighbour():
    eq(I("a", "b", "c"), I("a", "c", "q"), I("a", "b", "n", "c"), I("a", "n", "c", "q"), [])


def check_keyed_delete_edit():
    eq(
        [{"id": "a", "v": 1}, {"id": "b"}],
        I("b", "c"),
        [{"id": "a", "v": 2}, {"id": "b"}],
        [{"id": "a", "v": 2}, {"id": "b"}, {"id": "c"}],
        ["[a]"],
    )


def check_keyed_reorder():
    eq(I("a", "b", "c"), I("c", "b", "a"), I("b", "a", "c"), I("c", "b", "a"), [])


def check_not_keyed():
    eq([1], [1, 2], [1, 3], [1, 2], [""])
    eq([], I("a", "a"), I("b"), I("a", "a"), [""])
    eq([], [{"id": 1}], I("b"), [{"id": 1}], [""])


def check_empty_is_keyed():
    eq(I("a", "b"), [], I("a", "b", "c"), I("c"), [])
    eq([1, 2], [], I("c"), I("c"), [])


def check_nested_path():
    eq(
        {"s": [{"id": "b", "c": 1}]},
        {"s": [{"id": "b", "c": 2}]},
        {"s": [{"id": "b", "c": 3}]},
        None,
        ["/s[b]/c"],
    )


def check_inputs_untouched():
    b, o, t = (
        {"a": I("x"), "k": {"q": [1]}},
        {"a": I("x", "y"), "k": {"q": [1]}},
        {"a": I("z", "x"), "k": {"q": [1]}, "n": {"m": []}},
    )
    keep = copy.deepcopy((b, o, t))
    got, _ = merge3(b, o, t)
    assert (b, o, t) == keep
    ids = set()

    def walk(v):
        if type(v) in (dict, list):
            ids.add(id(v))
            [walk(x) for x in (v.values() if type(v) is dict else v)]

    for v in (b, o, t):
        walk(v)
    old = set(ids)
    ids.clear()
    walk(got)
    assert not old & ids


def value(r, d):
    k = r.random()
    if d == 0 or k < 0.35:
        return r.choice((0, 1, 1.0, True, False, None, "a", "b", 2))
    if k < 0.7:
        return {x: value(r, d - 1) for x in r.sample(["a", "b", "c/d", "e~", "f"], r.randint(0, 4))}
    if k < 0.92:
        return [
            {"id": x, **{y: value(r, d - 1) for y in r.sample("vw", r.randint(0, 2))}}
            for x in r.sample("abcdef", r.randint(0, 5))
        ]
    return [value(r, 0) for _ in range(r.randint(0, 3))]


def edit(r, v, d):
    v = copy.deepcopy(v)
    if r.random() < 0.12:
        return value(r, d)
    if type(v) is dict:
        for k in list(v):
            x = r.random()
            if x < 0.15 and k != "id":
                del v[k]
            elif x < 0.5 and k != "id":
                v[k] = edit(r, v[k], d - 1 if d else 0)
        if r.random() < 0.3:
            v[r.choice(["g", "a", "b"])] = value(r, max(d - 1, 0))
    elif type(v) is list and R.keyed(v):
        v = [edit(r, i, d - 1 if d else 0) if r.random() < 0.4 else i for i in v if r.random() > 0.2]
        for _ in range(r.randint(0, 2)):
            v.insert(r.randint(0, len(v)), {"id": r.choice("abcdefgh")})
        if r.random() < 0.2:
            r.shuffle(v)
    elif r.random() < 0.5:
        v = value(r, 0)
    return v


def same(seed, d):
    r = random.Random(seed)
    b = value(r, d) if r.random() < 0.2 else {"r": value(r, d), "s": value(r, d)}
    eq(b, edit(r, b, d), edit(r, b, d))


def check_random_flat():
    [same(i, 1) for i in range(400)]


def check_random_deep():
    [same(i, 3) for i in range(1000, 1500)]
