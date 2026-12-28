"""A text buffer for the letters a, b, c and d that can hold texts far too long for the memory.

A Buffer starts with a text. Positions count from 0, and `low, high` means low <= position < high.

- insert(at, text) puts a text in front of position `at`, or at the end if `at` is the size.
- delete(low, high) removes a part.
- copy(low, high, at) inserts a copy of a part in front of position `at`, which may lie inside the part.
- move(low, high, at) takes a part out and puts it back in front of the letter that is at position `at`
  now, or at the end if `at` is the size. ValueError if low < at < high; with `at` equal to low or high
  nothing changes.
- reverse(low, high) turns the order of a part around.
- swap(x, y, low, high) turns every x into y and every y into x in a part.
- undo() takes back the last change that is not taken back yet, redo() brings back the change that was
  taken back last. Both return True, or False if there is nothing to do. A new change makes redo()
  impossible. A call that raises an error, or whose part or text is empty, is no change. All other
  calls are one, even if the text stays the same.
- size() is the number of letters. read(low, high) returns a part as a text. count(x, low, high) is how
  often a letter is in a part. find(x, start) is the position of the first x at `start` or later, or None.
- ValueError if a position is below 0 or above the size, if low > high, or for a letter other than a, b, c
  and d. `at`, `low`, `high` and `start` may all be equal to the size.

Every call takes about as many steps as the size has digits, however often parts were copied. Nodes are
never changed, because old versions and copies share them.
"""

import random

LETTERS = "abcd"
SAME = (0, 1, 2, 3)
NOTHING = (0, 0, 0, 0)


class Node:
    """A letter with everything left and right of it. `turned` and `names` still have to reach the children."""

    __slots__ = ("left", "letter", "right", "size", "counts", "turned", "names")

    def __init__(self, left, letter, right, turned=False, names=SAME):
        self.left, self.letter, self.right, self.turned, self.names = left, letter, right, turned, names
        self.size = size(left) + 1 + size(right)
        counts = [a + b for a, b in zip(counts_of(left), counts_of(right))]
        counts[letter] += 1
        self.counts = tuple(counts)


def size(node):
    return node.size if node else 0


def counts_of(node):
    return node.counts if node else NOTHING


def changed(node, turned, names):
    """The same letters, turned around or renamed: letter n becomes names[n]."""
    if node is None or (not turned and names == SAME):
        return node
    new = Node.__new__(Node)
    new.left, new.right = (node.right, node.left) if turned else (node.left, node.right)
    new.letter, new.size = names[node.letter], node.size
    counts = [0] * 4
    for letter, count in enumerate(node.counts):
        counts[names[letter]] += count
    new.counts = tuple(counts)
    new.turned = node.turned != turned
    new.names = tuple(names[name] for name in node.names)
    return new


def children(node):
    return changed(node.left, node.turned, node.names), changed(node.right, node.turned, node.names)


def build(text):
    if not text:
        return None
    middle = len(text) // 2
    return Node(build(text[:middle]), LETTERS.index(text[middle]), build(text[middle + 1 :]))


def join(a, b):
    if a is None or b is None:
        return a or b
    # The bigger side is more likely to stay on top. Fixed priorities would not survive copies.
    if random.randrange(a.size + b.size) < a.size:
        left, right = children(a)
        return Node(left, a.letter, join(right, b))
    left, right = children(b)
    return Node(join(a, left), b.letter, right)


def split(node, at):
    """The first `at` letters and the rest."""
    if node is None:
        return None, None
    left, right = children(node)
    if at <= size(left):
        first, rest = split(left, at)
        return first, Node(rest, node.letter, right)
    first, rest = split(right, at - size(left) - 1)
    return Node(left, node.letter, first), rest


def cut(node, low, high):
    rest, after = split(node, high)
    before, part = split(rest, low)
    return before, part, after


def number(x):
    if not isinstance(x, str) or len(x) != 1 or x not in LETTERS:
        raise ValueError(f"no letter: {x!r}")
    return LETTERS.index(x)


class Buffer:
    def __init__(self, text=""):
        for x in text:
            number(x)
        self._text = build(text)
        self._before, self._after = [], []

    def _check(self, low, high):
        if not 0 <= low <= high <= self.size():
            raise ValueError("position")

    def _change(self, text):
        self._before.append(self._text)
        self._after.clear()
        self._text = text

    def insert(self, at, text):
        self._check(at, at)
        for x in text:
            number(x)
        if text:
            first, rest = split(self._text, at)
            self._change(join(join(first, build(text)), rest))

    def delete(self, low, high):
        self._check(low, high)
        if low < high:
            before, _, after = cut(self._text, low, high)
            self._change(join(before, after))

    def copy(self, low, high, at):
        self._check(low, high)
        self._check(at, at)
        if low < high:
            _, part, _ = cut(self._text, low, high)
            first, rest = split(self._text, at)
            self._change(join(join(first, part), rest))

    def move(self, low, high, at):
        self._check(low, high)
        self._check(at, at)
        if low < at < high:
            raise ValueError("the target is inside the part")
        if low < high:
            before, part, after = cut(self._text, low, high)
            first, rest = split(join(before, after), at if at <= low else at - (high - low))
            self._change(join(join(first, part), rest))

    def reverse(self, low, high):
        self._check(low, high)
        if low < high:
            before, part, after = cut(self._text, low, high)
            self._change(join(join(before, changed(part, True, SAME)), after))

    def swap(self, x, y, low, high):
        names = list(SAME)
        names[number(x)], names[number(y)] = number(y), number(x)
        self._check(low, high)
        if low < high:
            before, part, after = cut(self._text, low, high)
            self._change(join(join(before, changed(part, False, tuple(names))), after))

    def undo(self):
        if not self._before:
            return False
        self._after.append(self._text)
        self._text = self._before.pop()
        return True

    def redo(self):
        if not self._after:
            return False
        self._before.append(self._text)
        self._text = self._after.pop()
        return True

    def size(self):
        return size(self._text)

    def read(self, low, high):
        self._check(low, high)
        letters, todo = [], [cut(self._text, low, high)[1]]
        while todo:
            node = todo.pop()
            if isinstance(node, int):
                letters.append(LETTERS[node])
            elif node:
                left, right = children(node)
                todo += [right, node.letter, left]
        return "".join(letters)

    def count(self, x, low, high):
        letter = number(x)
        self._check(low, high)
        return counts_of(cut(self._text, low, high)[1])[letter]

    def find(self, x, start):
        letter = number(x)
        self._check(start, start)
        node, at = split(self._text, start)[1], start
        if not counts_of(node)[letter]:
            return None
        while True:
            left, right = children(node)
            if counts_of(left)[letter]:
                node = left
            elif node.letter == letter:
                return at + size(left)
            else:
                node, at = right, at + size(left) + 1
