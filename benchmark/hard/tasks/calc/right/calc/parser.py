"""Text to syntax tree. Nodes are tuples: ("num", n), ("name", s), ("neg", x), ("not", x),
("bin", op, a, b), ("cmp", first, ((op, x), ...)), ("and", a, b), ("or", a, b), ("if", test, a, b).

From weak to strong: `a if test else b`, or, and, not, comparisons, + -, * / %, unary minus, **.
"""
import re

TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([A-Za-z_]\w*)|(\*\*|<=|>=|==|!=|[-+*/%()<>]))")
WORDS = {"and", "or", "not", "if", "else"}
COMPARE = {"<", "<=", ">", ">=", "==", "!="}


def tokens(text):
    out, at, text = [], 0, text.rstrip()
    while at < len(text):
        match = TOKEN.match(text, at)
        if not match:
            raise SyntaxError(f"bad character at {at}")
        number, name, sign = match.groups()
        if number:
            out.append(("num", float(number) if "." in number else int(number)))
        elif name and name not in WORDS:
            out.append(("name", name))
        else:
            out.append(("op", name or sign))
        at = match.end()
    return out + [("end", None)]


class Parser:
    def __init__(self, text):
        self.items, self.at = tokens(text), 0

    def take(self, *signs):
        kind, value = self.items[self.at]
        if kind == "op" and value in signs:
            self.at += 1
            return value
        return None

    def expect(self, sign):
        if not self.take(sign):
            raise SyntaxError(f"{sign} expected")

    def parse(self):
        tree = self.choice()
        if self.items[self.at][0] != "end":
            raise SyntaxError("text after the end")
        return tree

    def choice(self):
        tree = self.either()
        if self.take("if"):
            test = self.either()
            self.expect("else")
            return ("if", test, tree, self.choice())
        return tree

    def either(self):
        tree = self.both()
        while self.take("or"):
            tree = ("or", tree, self.both())
        return tree

    def both(self):
        tree = self.negation()
        while self.take("and"):
            tree = ("and", tree, self.negation())
        return tree

    def negation(self):
        if self.take("not"):
            return ("not", self.negation())
        return self.comparison()

    def comparison(self):
        first, rest = self.sum(), []
        while sign := self.take(*COMPARE):
            rest.append((sign, self.sum()))
        return ("cmp", first, tuple(rest)) if rest else first

    def sum(self):
        tree = self.product()
        while sign := self.take("+", "-"):
            tree = ("bin", sign, tree, self.product())
        return tree

    def product(self):
        tree = self.unary()
        while sign := self.take("*", "/", "%"):
            tree = ("bin", sign, tree, self.unary())
        return tree

    def unary(self):
        if self.take("-"):
            return ("neg", self.unary())
        return self.power()

    def power(self):
        tree = self.atom()
        if self.take("**"):
            return ("bin", "**", tree, self.unary())
        return tree

    def atom(self):
        if self.take("("):
            tree = self.choice()
            self.expect(")")
            return tree
        kind, value = self.items[self.at]
        if kind not in ("num", "name"):
            raise SyntaxError("value expected")
        self.at += 1
        return (kind, value)
