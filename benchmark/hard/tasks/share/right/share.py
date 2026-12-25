from fractions import Fraction


def share(total, parts):
    names = [name for name, _, _ in parts]
    if len(set(names)) != len(names) or total < 0:
        raise ValueError("names or total")
    if any(weight < 0 or (cap is not None and cap < 0) for _, weight, cap in parts):
        raise ValueError("weight or cap")
    out = {name: 0 for name in names}
    open_ = [(i, name, weight, cap) for i, (name, weight, cap) in enumerate(parts) if weight > 0]
    left = total
    while left and open_:
        whole = sum(p[2] for p in open_)
        exact = {p[1]: Fraction(left * p[2], whole) for p in open_}
        over = [p for p in open_ if p[3] is not None and exact[p[1]] > p[3]]
        if over:
            for p in over:
                out[p[1]] = p[3]
                left -= p[3]
            open_ = [p for p in open_ if p not in over]
            continue
        for p in open_:
            out[p[1]] = int(exact[p[1]])
            left -= out[p[1]]
        order = sorted(open_, key=lambda p: (-(exact[p[1]] % 1), p[2], p[0]))
        for p in order:
            if left:
                out[p[1]] += 1
                left -= 1
        break
    if left:
        raise ValueError("cents are left")
    return out
