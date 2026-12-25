"""Each entry replaces one place of the right program with a mistake: (file, right text, wrong text)."""

BUGS = [
    (
        "calc/parser.py",
        (
            '        if self.take("-"):\n'
            '            return ("neg", self.unary())\n'
            "        return self.power()\n"
            "\n"
            "    def power(self):\n"
            "        tree = self.atom()\n"
            '        if self.take("**"):\n'
            '            return ("bin", "**", tree, self.unary())\n'
            "        return tree\n"
        ),
        (
            '        if self.take("-"):\n'
            '            return ("neg", self.unary())\n'
            "        return self.power()\n"
            "\n"
            "    def power(self):\n"
            "        tree = self.atom()\n"
            '        while self.take("**"):\n'
            '            tree = ("bin", "**", tree, ("neg", self.atom()) if self.take("-") else self.atom())\n'
            "        return tree\n"
        ),
    ),
    (
        "calc/parser.py",
        (
            "            test = self.either()\n"
            '            self.expect("else")\n'
            '            return ("if", test, tree, self.choice())\n'
        ),
        (
            "            test = self.either()\n"
            '            self.expect("else")\n'
            '            return ("if", test, tree, self.either())\n'
        ),
    ),
    (
        "calc/evaluate.py",
        ("            rest = abs(a) % abs(b)\n" "            return -rest if a < 0 else rest\n"),
        ("            rest = abs(a) % abs(b)\n" "            return -rest if a < 0 or b < 0 else rest\n"),
    ),
    (
        "calc/evaluate.py",
        (
            "    for sign, part in tree[2]:\n"
            "        right = evaluate(part, names)\n"
            "        if not COMPARE[sign](left, right):\n"
            "            return False\n"
            "        left = right\n"
            "    return True\n"
        ),
        (
            "    parts = [(sign, evaluate(part, names)) for sign, part in tree[2]]\n"
            "    for sign, right in parts:\n"
            "        if not COMPARE[sign](left, right):\n"
            "            return False\n"
            "        left = right\n"
            "    return True\n"
        ),
    ),
    (
        "calc/evaluate.py",
        ("        return bool(evaluate(tree[1], names)) or bool(evaluate(tree[2], names))\n"),
        ("        return evaluate(tree[1], names) or evaluate(tree[2], names)\n"),
    ),
    (
        "calc/optimise.py",
        (
            "    except CalcError:\n"
            "        return tree\n"
            '    return tree if isinstance(value, bool) else ("num", value)\n'
        ),
        (
            "    except CalcError:\n"
            "        return tree\n"
            '    return ("num", int(value) if isinstance(value, bool) else value)\n'
        ),
    ),
    (
        "calc/optimise.py",
        (
            "            if isinstance(a[3][1], int) and isinstance(b[1], int) and whole(a[2]):\n"
            '                return ("bin", sign, a[2], ("num", a[3][1] + b[1]))\n'
        ),
        (
            "            if isinstance(a[3][1], int) and isinstance(b[1], int) and whole(a[2]):\n"
            '                return ("bin", sign, a[2], ("num", a[3][1] + b[1]))\n'
            '        if sign == "*" and ("num", 0) in (a, b):\n'
            '            return ("num", 0)\n'
            '        if sign == "**" and b == ("num", 1) or sign in "*/" and b == ("num", 1):\n'
            "            return a\n"
        ),
    ),
    (
        "calc/optimise.py",
        ('    return tree[0] == "bin" and tree[1] in "+-*" and whole(tree[2]) and whole(tree[3])\n'),
        ('    return tree[0] == "name" or tree[0] == "bin" and whole(tree[2]) and whole(tree[3])\n'),
    ),
    (
        "calc/__init__.py",
        (
            "def calculate(text, names=None, strict=True):\n"
            "    if text not in _trees:\n"
            "        _trees[text] = optimise(Parser(text).parse())\n"
            "    names = dict(names or {})\n"
            "    return evaluate(_trees[text], names if strict else Zeros(names))\n"
        ),
        (
            "def calculate(text, names=None, strict=True):\n"
            '    key = "".join(text.split())\n'
            "    if key not in _trees:\n"
            "        _trees[key] = optimise(Parser(text).parse())\n"
            "    names = dict(names or {})\n"
            "    return evaluate(_trees[key], names if strict else Zeros(names))\n"
        ),
    ),
]
