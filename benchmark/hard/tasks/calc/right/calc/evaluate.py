"""Value of a syntax tree."""
import math
import operator


class CalcError(Exception):
    """Unknown name, division by zero, or a result that is no real number."""


COMPARE = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "==": operator.eq, "!=": operator.ne}


def apply(sign, a, b):
    try:
        if sign == "+":
            return a + b
        if sign == "-":
            return a - b
        if sign == "*":
            return a * b
        if sign == "/":
            return a / b
        if sign == "%":
            # The result has the sign of the left side.
            rest = abs(a) % abs(b)
            return -rest if a < 0 else rest
        value = a ** b
    except (ZeroDivisionError, OverflowError) as error:
        raise CalcError(str(error)) from error
    if isinstance(value, complex):
        raise CalcError("no real number")
    return value


def evaluate(tree, names):
    """`and`, `or`, `not` and comparisons give True or False. The right side of `and` and `or`, the
    branch of `if` that is not taken, and the rest of a comparison chain after a false part are not
    evaluated. `a < b < c` means `a < b and b < c`, with b evaluated once."""
    kind = tree[0]
    if kind == "num":
        return tree[1]
    if kind == "name":
        if tree[1] not in names:
            raise CalcError(f"unknown name {tree[1]}")
        return names[tree[1]]
    if kind == "neg":
        return -evaluate(tree[1], names)
    if kind == "not":
        return not evaluate(tree[1], names)
    if kind == "bin":
        return apply(tree[1], evaluate(tree[2], names), evaluate(tree[3], names))
    if kind == "and":
        return bool(evaluate(tree[1], names)) and bool(evaluate(tree[2], names))
    if kind == "or":
        return bool(evaluate(tree[1], names)) or bool(evaluate(tree[2], names))
    if kind == "if":
        return evaluate(tree[2] if evaluate(tree[1], names) else tree[3], names)
    left = evaluate(tree[1], names)
    for sign, part in tree[2]:
        right = evaluate(part, names)
        if not COMPARE[sign](left, right):
            return False
        left = right
    return True
