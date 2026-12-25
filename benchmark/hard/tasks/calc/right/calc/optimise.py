"""Makes a syntax tree smaller. This never changes a value, its type, or whether an error is raised."""
from calc.evaluate import CalcError, evaluate


def constant(tree):
    return tree[0] == "num"


def fold(tree):
    """Calculate a node whose parts are all constants. An error stays for the evaluation."""
    try:
        value = evaluate(tree, {})
    except CalcError:
        return tree
    return tree if isinstance(value, bool) else ("num", value)


def optimise(tree):
    kind = tree[0]
    if kind in ("num", "name"):
        return tree
    if kind in ("neg", "not"):
        part = optimise(tree[1])
        return fold((kind, part)) if constant(part) else (kind, part)
    if kind == "bin":
        sign, a, b = tree[1], optimise(tree[2]), optimise(tree[3])
        if constant(a) and constant(b):
            return fold(("bin", sign, a, b))
        # x + 1 + 2 becomes x + 3, and x - 1 - 2 becomes x - 3. Only whole numbers, because of rounding.
        if sign in "+-" and constant(b) and a[0] == "bin" and a[1] == sign and constant(a[3]):
            if isinstance(a[3][1], int) and isinstance(b[1], int) and whole(a[2]):
                return ("bin", sign, a[2], ("num", a[3][1] + b[1]))
        return ("bin", sign, a, b)
    if kind in ("and", "or"):
        return (kind, optimise(tree[1]), optimise(tree[2]))
    if kind == "if":
        test, a, b = (optimise(part) for part in tree[1:])
        if constant(test):
            return a if test[1] else b
        return ("if", test, a, b)
    return ("cmp", optimise(tree[1]), tuple((sign, optimise(part)) for sign, part in tree[2]))


def whole(tree):
    """True if the value is certainly a whole number. The value of a name is not known here."""
    if tree[0] == "num":
        return isinstance(tree[1], int)
    return tree[0] == "bin" and tree[1] in "+-*" and whole(tree[2]) and whole(tree[3])
