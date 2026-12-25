"""Hidden checks. They run in the sandbox beside the answer and a right program (`ref_...`)."""

# ruff: noqa
from sandbox_tools import raises

import random, sys, types
from calc import calculate, CalcError
import calc.optimise, calc.parser

O, P = sys.modules["calc.optimise"], sys.modules["calc.parser"]
import ref_calc as R


def is_(text, want, names=None, **k):
    got = calculate(text, names, **k)
    assert type(got) is type(want) and got == want, (text, got, want)


def bad(text, names=None):
    raises(CalcError, lambda: calculate(text, names))


def check_power_right():
    is_("2 ** 3 ** 2", 512)
    is_("2 ** -1 ** 2", 0.5)
    is_("2 ** 3 ** 0 ** 5", 2)


def check_power_unary():
    is_("-2 ** 2", -4)
    is_("2 ** -1", 0.5)
    is_("2 ** --1", 2)
    is_("(-2) ** 2", 4)


def check_modulo():
    is_("5 % -3", 2)
    is_("-5 % 3", -2)
    is_("-5 % -3", -2)
    is_("5.5 % -2", 1.5)


def check_choice_chain():
    is_("1 if 0 else 2 if 0 else 3", 3)
    is_("1 if a == 1 else 2 if a == 2 else 3", 2, {"a": 2})


def check_compare_lazy():
    is_("1 < 0 < q", False)
    is_("3 > 2 > 1", True)
    is_("1 < 3 < 2", False)
    bad("0 < 1 < q")


def check_not_type():
    is_("not 1", False)
    is_("not 0", True)
    is_("not not 5", True)
    is_("(not 0) == 1", True)
    is_("-(not 0)", -1)
    is_("not (1 - 1)", True)


def check_compare_type():
    is_("(1 < 2) + 0", 1)
    is_("1 < 2", True)
    is_("0 or 3", True)
    is_("2 and 0.0", False)


def check_times_zero():
    bad("x * 0")
    bad("0 * x")
    is_("x * 0", 0.0, {"x": 1.5})
    is_("(1 / 0 if 0 else 5) * 1", 5)
    bad("(1 / 0) * 0")


def check_times_one():
    is_("x / 1", 2.0, {"x": 2})
    is_("x * 1", 1, {"x": True})
    is_("x ** 1", 1, {"x": True})
    is_("x * 1.0", 2.0, {"x": 2})


def check_reassociate():
    is_("x + 1 + 2", 0.1 + 1 + 2, {"x": 0.1})
    is_("x - 1 - 2", 1e16 - 1 - 2, {"x": 1e16})
    is_("x - 1 - 2", 2, {"x": 5})


def check_reassociate_division():
    is_("9007199254740993 / 1 + 1 + 1", 9007199254740993 / 1 + 1 + 1)
    is_("7 / 2 + 1 + 1", 5.5)


def check_cache_space():
    is_("a", 1, {"a": 1, "nota": 9})
    is_("not a", False, {"a": 1, "nota": 9})
    is_("nota", 9, {"a": 1, "nota": 9})
    raises(SyntaxError, lambda: calculate("1 2"))
    is_("12", 12)
    raises(SyntaxError, lambda: calculate("1 2"))


def check_strict():
    is_("zz + 1", 1, strict=False)
    bad("zz + 1")
    is_("zz * 0", 0, strict=False)


def check_lazy_errors():
    is_("0 and 1 / 0", False)
    is_("1 or 1 / 0", True)
    is_("1 if 1 else 1 / 0", 1)
    bad("1 / 0")
    bad("(-8) ** 0.5")
    bad("5 % 0")


def check_still_optimises():
    f = lambda t: O.optimise(P.Parser(t).parse())
    assert (
        f("2 * 3 + 4") == ("num", 10)
        and f("x + 2 * 3") == ("bin", "+", ("name", "x"), ("num", 6))
        and f("1 if 1 else x") == ("num", 1)
    )


def make(r, d):
    k = r.random()
    if d == 0 or k < 0.15:
        return r.choice(("0", "1", "2", "3", "1.0", "0.5", "7", "a", "b", "c", "q"))
    m = lambda: make(r, d - 1)
    if k < 0.6:
        return f"{m()} {r.choice(['+', '-', '*', '/', '%', '+', '-', '*'])} {m()}"
    if k < 0.65:
        return f"{m()} ** {r.choice('0123')}"
    if k < 0.72:
        return f"-{m()}"
    if k < 0.78:
        return f"({m()})"
    if k < 0.85:
        return f"({m()} {r.choice(['<', '<=', '==', '>'])} {m()} {r.choice(['<', '!=', '>='])} {m()})"
    if k < 0.9:
        return f"(not {m()})"
    if k < 0.95:
        return f"({m()} {r.choice(['and', 'or'])} {m()})"
    return f"({m()} if {m()} else {m()})"


def run(f, t, n, s, errors):
    try:
        v = f(t, n, s)
    except errors as e:
        return "error"
    return (type(v).__name__, repr(v))


def same(seed, d):
    r = random.Random(seed)
    t = make(r, d)
    n = {
        "a": r.choice((1, 2, 0.1, True, -3)),
        "b": r.choice((0, 5, 1e16, -0.0)),
        "c": r.choice((3, 2.5, False)),
    }
    if t.count("**") > 2:
        return
    s = r.random() < 0.8
    got, want = run(calculate, t, n, s, CalcError), run(R.calculate, t, n, s, R.CalcError)
    assert got == want, (t, n, got, want)


def check_random_small():
    [same(i, 2) for i in range(3000)]


def check_random_big():
    [same(i, 4) for i in range(5000, 7000)]
