"""Hidden checks. They run in the sandbox beside the answer and a right program (`ref_...`)."""

# ruff: noqa
from sandbox_tools import raises

import random
from buffer import Buffer
import ref_buffer


def all_of(b):
    return b.read(0, b.size())


def after(text, *calls):
    b = Buffer(text)
    for name, *values in calls:
        getattr(b, name)(*values)
    return all_of(b)


def check_insert_and_delete():
    assert all_of(Buffer()) == "" and after("abc", ("insert", 1, "dd"), ("insert", 5, "a"), ("insert", 0, "b")) == "baddbca"
    assert after("abcd", ("delete", 1, 3)) == "ad" and after("abcd", ("delete", 0, 4), ("insert", 0, "c")) == "c"


def check_copy():
    assert after("abcd", ("copy", 1, 3, 2)) == "abbccd" and after("abcd", ("copy", 0, 4, 4)) == "abcdabcd" and after("abcd", ("copy", 2, 4, 0)) == "cdabcd"


def check_move():
    assert after("abcd", ("move", 0, 2, 4)) == "cdab" and after("abcd", ("move", 0, 2, 3)) == "cabd" and after("abcd", ("move", 2, 4, 1)) == "acdb"
    assert after("abcd", ("move", 1, 3, 1)) == "abcd" == after("abcd", ("move", 1, 3, 3))
    b = Buffer("abcd")
    raises(ValueError, lambda: b.move(1, 3, 2))
    b.move(1, 3, 3)
    assert b.undo() is True and b.undo() is False


def check_reverse():
    assert after("aabcd", ("reverse", 1, 5)) == "adcba" and after("abcd", ("reverse", 0, 3), ("reverse", 1, 4)) == "cdab"
    calls = (("reverse", 0, 8), ("reverse", 2, 6), ("insert", 4, "a"), ("reverse", 1, 9))
    assert after("abcdabcd", *calls) == naive("abcdabcd", calls)


def check_reverse_again():
    calls = [("reverse", 0, 40), ("reverse", 1, 39), ("reverse", 0, 38), ("reverse", 3, 40)]
    for n in range(1, 5):
        assert after("aabcd" * 8, *calls[:n]) == naive("aabcd" * 8, calls[:n])


def check_swaps_after_each_other():
    assert after("abcd", ("swap", "a", "b", 0, 4), ("swap", "b", "c", 0, 4)) == "cabd"
    calls = (("swap", "a", "b", 0, 8), ("swap", "b", "c", 0, 8), ("swap", "c", "d", 2, 7), ("swap", "a", "a", 0, 8))
    assert after("abcdabcd", *calls) == naive("abcdabcd", calls)


def check_swap_and_reverse():
    calls = (("swap", "a", "b", 0, 8), ("reverse", 1, 7), ("swap", "b", "c", 3, 8), ("reverse", 0, 5), ("swap", "a", "d", 0, 6), ("copy", 0, 8, 3), ("swap", "a", "c", 1, 13))
    assert after("abcdabcd", *calls) == naive("abcdabcd", calls)


def check_copies_are_independent():
    calls = (("copy", 0, 4, 4), ("swap", "a", "b", 0, 4), ("reverse", 4, 8), ("copy", 2, 6, 0), ("delete", 1, 3), ("swap", "c", "d", 0, 5))
    assert after("abcd", *calls) == naive("abcd", calls)


def check_count():
    b = Buffer("abcabd")
    assert [b.count("a", 0, 6), b.count("a", 1, 3), b.count("d", 0, 5), b.count("b", 2, 2)] == [2, 0, 0, 0]
    b.swap("a", "d", 0, 4)
    b.reverse(1, 6)
    assert [b.count(x, 0, 6) for x in "abcd"] == [0, 2, 1, 3] and b.count("d", 1, 3) == 1


def check_count_after_three_letters_changed_places():
    b, calls = Buffer("aaaabbbccd" * 3), [("swap", "a", "b", 0, 30), ("swap", "b", "c", 0, 30), ("reverse", 2, 29), ("swap", "a", "d", 1, 30)]
    for n, call in enumerate(calls, 1):
        getattr(b, call[0])(*call[1:])
        text = naive("aaaabbbccd" * 3, calls[:n])
        assert [b.count(x, low, 30) for x in "abcd" for low in (0, 7, 15)] == [text[low:].count(x) for x in "abcd" for low in (0, 7, 15)]


def check_find():
    b = Buffer("abcabd")
    assert [b.find("a", 0), b.find("a", 1), b.find("a", 4), b.find("d", 6), b.find("d", 5), b.find("c", 2)] == [0, 3, None, None, 5, 2]
    b.reverse(0, 6)
    b.swap("d", "a", 0, 3)
    assert [b.find("a", 0), b.find("d", 0), b.find("c", 0), b.find("d", 3)] == [0, 2, 3, None]
    assert Buffer().find("a", 0) is None


def check_undo_and_redo():
    b = Buffer("ab")
    assert b.undo() is False and b.redo() is False
    b.insert(2, "c")
    b.reverse(0, 3)
    assert b.undo() is True and all_of(b) == "abc" and b.undo() is True and b.undo() is False and all_of(b) == "ab"
    assert b.redo() is True and b.redo() is True and b.redo() is False and all_of(b) == "cba"
    b.undo()
    b.delete(0, 1)
    assert b.redo() is False and all_of(b) == "bc" and b.undo() is True and all_of(b) == "abc"
    b.undo()
    b.insert(0, "d")
    assert b.redo() is False and all_of(b) == "dab"


def check_what_counts_as_a_change():
    b = Buffer("ab")
    b.insert(1, "c")
    b.undo()
    for call in (lambda: b.insert(0, ""), lambda: b.delete(1, 1), lambda: b.copy(0, 0, 1), lambda: b.move(1, 1, 0), lambda: b.reverse(2, 2), lambda: b.swap("a", "b", 0, 0)):
        call()
    for call in (lambda: b.insert(3, "a"), lambda: b.delete(1, 3), lambda: b.insert(0, "x"), lambda: b.swap("a", "x", 0, 1)):
        raises(ValueError, call)
    assert b.redo() is True and all_of(b) == "acb"
    b.reverse(1, 2)
    b.swap("d", "d", 0, 3)
    assert b.undo() and b.undo() and all_of(b) == "acb" and b.undo() and not b.undo()


def check_errors():
    b = Buffer("abcd")
    for call in (lambda: b.insert(-1, "a"), lambda: b.insert(5, ""), lambda: b.insert(0, "ae"), lambda: b.delete(3, 2), lambda: b.copy(0, 5, 0), lambda: b.copy(0, 1, 5),
                 lambda: b.move(0, 1, -1), lambda: b.reverse(2, 1), lambda: b.swap("", "a", 0, 1), lambda: b.swap("ab", "a", 0, 1), lambda: b.read(0, 5), lambda: b.count("e", 0, 1),
                 lambda: b.count("a", 2, 1), lambda: b.find("a", 5), lambda: b.find("A", 0), lambda: Buffer("abx")):
        raises(ValueError, call)
    assert all_of(b) == "abcd" and b.undo() is False


def naive(text, calls):
    for name, *v in calls:
        if name == "insert":
            text = text[: v[0]] + v[1] + text[v[0] :]
        elif name == "delete":
            text = text[: v[0]] + text[v[1] :]
        elif name == "copy":
            text = text[: v[2]] + text[v[0] : v[1]] + text[v[2] :]
        elif name == "move":
            low, high, at = v
            rest, at = text[:low] + text[high:], at if at <= low else at - (high - low)
            text = rest[:at] + text[low:high] + rest[at:]
        elif name == "reverse":
            text = text[: v[0]] + text[v[0] : v[1]][::-1] + text[v[1] :]
        elif name == "swap":
            x, y, low, high = v
            text = text[:low] + text[low:high].translate(str.maketrans(x + y, y + x)) + text[high:]
    return text


def random_call(r, size):
    low, high = sorted((r.randint(0, size), r.randint(0, size)))
    name = r.choice(("insert", "delete", "copy", "move", "reverse", "reverse", "swap", "swap"))
    if name == "insert":
        return name, low, "".join(r.choices("abcd", k=r.randint(0, 5)))
    if name == "delete":
        return name, low, min(high, low + max(1, size // 5))
    if name == "copy":
        return name, low, high, r.randint(0, size)
    if name == "move":
        return name, low, high, r.choice((r.randint(0, low), r.randint(high, size)))
    return (name, low, high) if name == "reverse" else (name, *r.sample("abcd", 2), low, high)


def small(seed, steps):
    r = random.Random(seed)
    text = "".join(r.choices("abcd", k=r.randint(0, 9)))
    b, texts, undone = Buffer(text), [text], []
    for _ in range(steps):
        if r.random() < 0.2:
            assert b.undo() is (len(texts) > 1)
            if len(texts) > 1:
                undone.append(texts.pop())
        elif r.random() < 0.1:
            assert b.redo() is bool(undone)
            if undone:
                texts.append(undone.pop())
        else:
            call = random_call(r, len(texts[-1]))
            getattr(b, call[0])(*call[1:])
            if (call[2] if call[0] == "insert" else call[-2] < call[-1] if call[0] in ("swap", "reverse", "delete") else call[1] < call[2]):
                texts.append(naive(texts[-1], [call]))
                undone.clear()
        text = texts[-1]
        assert b.size() == len(text) and all_of(b) == text
        low, high, x = *sorted((r.randint(0, len(text)), r.randint(0, len(text)))), r.choice("abcd")
        assert b.count(x, low, high) == text[low:high].count(x)
        assert b.find(x, low) == (text.find(x, low) if x in text[low:] else None)


def check_random_small():
    [small(i, 30) for i in range(120)]


def check_random_medium():
    [small(i, 150) for i in range(500, 510)]


def check_doubling():
    b = Buffer("abc")
    for n in range(80):
        b.copy(0, b.size(), b.size())
    size = 3 * 2**80
    assert b.size() == size and b.count("b", 1, size - 1) == 2**80 and b.read(size // 2 - 2, size // 2 + 2) == "bcab"
    b.reverse(1, size)
    b.swap("a", "d", size // 3, size)
    assert b.read(0, 4) == "acba" and b.read(size - 4, size) == "bdcb" and b.find("d", 0) == size // 3 + next(k for k in range(3) if (size // 3 + k) % 3 == 0)
    b.delete(5, size - 5)
    assert b.size() == 10


def large(seed, steps):
    r, first = random.Random(seed), "".join(random.Random(seed).choices("abcd", k=300))
    a, b = Buffer(first), ref_buffer.Buffer(first)
    for _ in range(40):
        for x in (a, b):
            x.copy(0, x.size(), x.size() // 3)
    for step in range(steps):
        call = random_call(r, b.size()) if r.random() < 0.8 else (r.choice(("undo", "undo", "redo")),)
        if call[0] == "copy" and b.size() > 10**30:
            continue
        for x in (a, b):
            getattr(x, call[0])(*call[1:])
        size, x = b.size(), r.choice("abcd")
        assert a.size() == size
        low, high = sorted((r.randint(0, size), r.randint(0, size)))
        assert a.count(x, low, high) == b.count(x, low, high) and a.find(x, low) == b.find(x, low)
        assert a.read(low, min(size, low + 20)) == b.read(low, min(size, low + 20))


def check_random_large():
    [large(i, 60) for i in range(3)]


def check_many_small_inserts():
    b = Buffer()
    for n in range(3000):
        b.insert(n, "abcd"[n % 4])
    for n in range(1000):
        b.insert(0, "a")
    assert b.count("a", 0, 4000) == 1750 and b.read(998, 1006) == "aaabcdab"


def check_many_calls():
    large(99, 500)
