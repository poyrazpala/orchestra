"""Each entry replaces one place of the right program with a mistake: (file, right text, wrong text)."""

BUGS = [
    (
        "share.py",
        ("exact[p[1]] > p[3]]"),
        ("exact[p[1]] >= p[3] + 1]"),
    ),
    (
        "share.py",
        ("        whole = sum(p[2] for p in open_)"),
        ("        whole = sum(p[1] for p in parts)"),
    ),
    (
        "share.py",
        ("key=lambda p: (-(exact[p[1]] % 1), p[2], p[0])"),
        ("key=lambda p: (-(exact[p[1]] % 1), -p[2], p[0])"),
    ),
    (
        "share.py",
        ("key=lambda p: (-(exact[p[1]] % 1), p[2], p[0])"),
        ("key=lambda p: (-(exact[p[1]] % 1), p[0])"),
    ),
    (
        "share.py",
        ("key=lambda p: (-(exact[p[1]] % 1), p[2], p[0])"),
        ("key=lambda p: (-(exact[p[1]] % 1), p[2], -p[0])"),
    ),
    (
        "share.py",
        ("key=lambda p: (-(exact[p[1]] % 1), p[2], p[0])"),
        ("key=lambda p: (-(exact[p[1]] % 1), p[2], p[1])"),
    ),
    (
        "share.py",
        ("key=lambda p: (-(exact[p[1]] % 1), p[2], p[0])"),
        ("key=lambda p: (p[2], p[0])"),
    ),
    (
        "share.py",
        ("key=lambda p: (-(exact[p[1]] % 1), p[2], p[0])"),
        ("key=lambda p: (-exact[p[1]], p[2], p[0])"),
    ),
    (
        "share.py",
        ("                out[p[1]] += 1\n" "                left -= 1\n"),
        ("                out[p[1]] += left\n" "                left = 0\n"),
    ),
    (
        "share.py",
        ("    if left:\n" '        raise ValueError("cents are left")\n'),
        (""),
    ),
    (
        "share.py",
        ("    while left and open_:"),
        ("    if not any(p[1] for p in parts):\n" "        raise ValueError\n" "    while left and open_:"),
    ),
    (
        "share.py",
        ("if weight > 0]"),
        ("]"),
    ),
    (
        "share.py",
        ("p[3] is not None and exact"),
        ("p[3] and exact"),
    ),
    (
        "share.py",
        ("    if len(set(names)) != len(names) or total < 0:"),
        ("    if total < 0:"),
    ),
    (
        "share.py",
        ("    if len(set(names)) != len(names) or total < 0:"),
        ("    if len(set(names)) != len(names):"),
    ),
    (
        "share.py",
        ("weight < 0 or (cap is not None and cap < 0)"),
        ("cap is not None and cap < 0"),
    ),
    (
        "share.py",
        ("weight < 0 or (cap is not None and cap < 0)"),
        ("weight < 0"),
    ),
    (
        "share.py",
        ("    out = {name: 0 for name in names}\n"),
        ("    out = {name: 0 for name, weight, _ in parts if weight}\n"),
    ),
    (
        "share.py",
        ("    return out\n"),
        ("    return dict(sorted(out.items()))\n"),
    ),
    (
        "share.py",
        ("            open_ = [p for p in open_ if p not in over]\n" "            continue\n"),
        (
            "            open_ = [p for p in open_ if p not in over]\n"
            "            whole = sum(p[2] for p in open_)\n"
            "            exact = {p[1]: Fraction(left * p[2], whole) for p in open_}\n"
        ),
    ),
]
