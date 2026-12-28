"""Each entry replaces one place of the right program with a mistake: (file, right text, wrong text)."""

BUGS = [
    ("buffer.py", "new.names = tuple(names[name] for name in node.names)", "new.names = tuple(node.names[name] for name in names)"),
    ("buffer.py", "        counts[names[letter]] += count\n", "        counts[letter] += node.counts[names[letter]]\n"),
    ("buffer.py", "    new.turned = node.turned != turned\n", "    new.turned = node.turned or turned\n"),
    ("buffer.py", "changed(node.right, node.turned, node.names)", "changed(node.right, node.turned, SAME)"),
    ("buffer.py", "    if random.randrange(a.size + b.size) < a.size:\n", "    if a.size >= b.size:\n"),
    ("buffer.py", "    if not isinstance(x, str) or len(x) != 1 or x not in LETTERS:\n", "    if not isinstance(x, str) or not x or x not in LETTERS:\n"),
    ("buffer.py", "        self._after.clear()\n", "        self._after = self._after[:-1]\n"),
    ("buffer.py", "        if text:\n            first, rest", "        if text is not None:\n            first, rest"),
    ("buffer.py", "        self._check(low, high)\n        self._check(at, at)\n        if low < high:\n            _, part, _", "        self._check(low, high)\n        if low < high:\n            _, part, _"),
    ("buffer.py", "at if at <= low else at - (high - low)", "at if at <= high else at - (high - low)"),
    ("buffer.py", "        self._after.append(self._text)\n        self._text = self._before.pop()\n", "        self._text = self._before.pop()\n        self._after.append(self._text)\n"),
    ("buffer.py", "        if not counts_of(node)[letter]:\n", "        if not counts_of(self._text)[letter]:\n"),
]
