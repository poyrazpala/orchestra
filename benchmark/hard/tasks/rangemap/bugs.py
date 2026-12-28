"""Each entry replaces one place of the right program with a mistake: (file, right text, wrong text)."""

BUGS = [
    ("rangemap.py", "if low is not None and high is not None and low > high:", "if low is not None and high is not None and low >= high:"),
    ("rangemap.py", "                parts.append((a, min(b, low), value))\n            if b > high:", "                parts.append((a, min(b, low), value))\n            elif b > high:"),
    ("rangemap.py", "self._parts[-1][1] == a and self._parts[-1][2] == value", "self._parts[-1][2] == value"),
    ("rangemap.py", "self._parts[-1][1] == a and self._parts[-1][2] == value", "self._parts[-1][1] == a and self._parts[-1][2] is value and len(new) < 2"),
    ("rangemap.py", "            if a > at:\n", "            if not _:\n                continue\n            if a > at:\n"),
    ("rangemap.py", "            if a > at:\n                gaps.append((at, a))", "            if a > at + 1:\n                gaps.append((at, a))"),
    ("rangemap.py", "        if at < high:\n            gaps.append((at, high))\n", "        if at < high and at > low:\n            gaps.append((at, high))\n"),
    ("rangemap.py", "        if at < high:\n            gaps.append((at, high))\n", "        if at < high or not gaps:\n            gaps.append((at, high))\n"),
    ("rangemap.py", "            self._put(low, high, [(low, high, value)])\n", "            self._put(low, high, [(low, high, value)] if value else [])\n"),
    ("rangemap.py", "        for a, b in self._gaps(low, high):\n            self._put(a, b, [(a, b, value)])\n", "        for a, b in self._gaps(low, high)[:2]:\n            self._put(a, b, [(a, b, value)])\n"),
    ("rangemap.py", "        for a, b in self._gaps(low, high):\n            self._put(a, b, [(a, b, value)])\n", "        for a, b in self._gaps(low, high):\n            self._parts = sorted(self._parts + [(a, b, value)])\n"),
    ("rangemap.py", "[(a, b, value + amount) for a, b, value in self.ranges(low, high)]", "[(a, b, value + amount) for a, b, value in self._parts if low <= a and b <= high]"),
    ("rangemap.py", "[(a, b, value + amount) for a, b, value in self.ranges(low, high)]", "[(a, b, value + amount) for a, b, value in self.ranges(low, high) if value + amount]"),
    ("rangemap.py", "if a <= n < b), None)", "if a <= n < b and value), None)"),
    ("rangemap.py", "            a = a if low is None else max(a, low)\n            b = b if high is None else min(b, high)\n", "            a = max(a, low or a)\n            b = b if high is None else min(b, high)\n"),
    ("rangemap.py", "            a = a if low is None else max(a, low)\n            b = b if high is None else min(b, high)\n", "            a = a if low is None else max(a, low)\n            b = min(b, high or b)\n"),
    ("rangemap.py", "        return sum((b - a) * value for", "        return sum((b - a) * abs(value) for"),
    ("rangemap.py", "(max(a, start) for a, b, known in self._parts if known == value and b > start)", "(max(a, start) for a, b, known in self._parts if known == value and b >= start)"),
    ("rangemap.py", "(max(a, start) for a, b, known in self._parts if known == value and b > start)", "(a for a, b, known in self._parts if known == value and a >= start)"),
    ("rangemap.py", "        return max(self._gaps(low, high), key=lambda gap: gap[1] - gap[0], default=None)\n", "        return max(reversed(self._gaps(low, high)), key=lambda gap: gap[1] - gap[0], default=None)\n"),
]
