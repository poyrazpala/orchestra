"""calculate(text, names) gives the value of an expression. Unknown names count as 0 if strict is False."""
from calc.evaluate import CalcError, evaluate
from calc.optimise import optimise
from calc.parser import Parser

_trees = {}


class Zeros(dict):
    def __contains__(self, key):
        return True

    def __missing__(self, key):
        return 0


def calculate(text, names=None, strict=True):
    if text not in _trees:
        _trees[text] = optimise(Parser(text).parse())
    names = dict(names or {})
    return evaluate(_trees[text], names if strict else Zeros(names))
