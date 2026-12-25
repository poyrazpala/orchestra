"""Hidden checks. They run in the sandbox beside the answer and a right program (`ref_...`)."""

# ruff: noqa
from sandbox_tools import raises

import random
from stock.ledger import Ledger
from stock.errors import OutOfStock
from stock.report import summary
import ref_stock.errors, ref_stock.ledger, ref_stock.report


def led(*lots):
    l = Ledger()
    for x in lots:
        l.receive(*x)
    return l


def check_receive_errors():
    l = led(("a", 1, 5, "L1"))
    raises(ValueError, lambda: l.receive("a", 0, 5, "L2"))
    raises(ValueError, lambda: l.receive("a", 1, -1, "L3"))
    raises(ValueError, lambda: l.receive("b", 1, 5, "L1"))
    l.receive("a", 1, 0, "L2")
    assert l.available("a", 0) == 2


def check_picking_order():
    l = led(("a", 2, 1, "n"), ("a", 2, 10, "x", 50), ("a", 2, 100, "y", 40), ("a", 2, 1000, "z", 50))
    assert l.reserve("o", "a", 7, 0, 9) and l.ship("o", 1) == 200 + 20 + 2000 + 1


def check_expiry_edge():
    l = led(("a", 2, 1, "x", 10))
    assert l.available("a", 9) == 2 and l.available("a", 10) == 0 and l.available("q", 0) == 0


def check_ttl_edge():
    l = led(("a", 2, 1, "x"))
    assert l.reserve("o", "a", 2, 0, 5)
    assert l.available("a", 4) == 0 and l.available("a", 5) == 2
    raises(KeyError, lambda: l.ship("o", 5))


def check_all_or_nothing():
    l = led(("a", 2, 1, "x"))
    assert l.reserve("o", "a", 3, 0, 5) is False
    assert l.available("a", 0) == 2


def check_replace_uses_own_units():
    l = led(("a", 5, 1, "x"))
    assert l.reserve("o", "a", 4, 0, 5) and l.reserve("o", "a", 5, 1, 5)
    assert l.available("a", 1) == 0


def check_failed_replace_keeps_old():
    l = led(("a", 5, 1, "x"))
    l.reserve("o", "a", 4, 0, 5)
    assert l.reserve("o", "a", 6, 1, 50) is False
    assert l.available("a", 4) == 1 and l.available("a", 5) == 5


def check_reserve_after_ship():
    l = led(("a", 5, 1, "x"))
    l.reserve("o", "a", 1, 0, 5)
    l.ship("o", 0)
    raises(ValueError, lambda: l.reserve("o", "a", 1, 0, 5))
    raises(KeyError, lambda: l.ship("o", 0))


def check_ship_replaces_expired():
    l = led(("a", 2, 1, "x", 5), ("a", 3, 10, "y", 9), ("a", 4, 100, "z"))
    l.reserve("o", "a", 3, 0, 50)
    assert l.ship("o", 5) == 10 + 20
    assert summary(l, 5)[0]["on_hand"] == 6


def check_ship_out_of_stock_changes_nothing():
    l = led(("a", 2, 1, "x", 5), ("a", 1, 10, "y"))
    l.reserve("o", "a", 2, 0, 50)
    raises(OutOfStock, lambda: l.ship("o", 6))
    assert summary(l, 6)[0]["reserved"] == 2
    l.receive("a", 1, 7, "w")
    assert l.ship("o", 7) == 17


def check_replacement_ignores_foreign_holds():
    l = led(("a", 2, 1, "x", 5), ("a", 2, 10, "y"))
    l.reserve("o", "a", 2, 0, 50)
    l.reserve("p", "a", 1, 0, 50)
    raises(OutOfStock, lambda: l.ship("o", 6))
    assert l.cancel("p", 6) is True
    assert l.ship("o", 6) == 20


def check_cancel():
    l = led(("a", 2, 1, "x"))
    assert l.cancel("o", 0) is False
    l.reserve("o", "a", 2, 0, 5)
    assert l.cancel("o", 5) is False
    l.reserve("o", "a", 2, 5, 5)
    assert l.cancel("o", 6) is True and l.available("a", 6) == 2


def check_return_order():
    l = led(("a", 2, 1, "x", 50), ("a", 2, 10, "y", 60))
    l.reserve("o", "a", 4, 0, 9)
    l.ship("o", 0)
    assert l.give_back("o", 1, 1) == 10 and l.give_back("o", 2, 1) == 11 and l.available("a", 55) == 2


def check_return_order_after_replacement():
    l = led(("a", 1, 1, "x", 5), ("a", 2, 10, "y", 9), ("a", 2, 100, "z"))
    l.reserve("o", "a", 2, 0, 50)
    assert l.ship("o", 6) == 20
    assert l.give_back("o", 1, 7) == 10 and l.available("a", 7) == 3


def check_return_scraps():
    l = led(("a", 2, 7, "x", 5))
    l.reserve("o", "a", 2, 0, 9)
    l.ship("o", 1)
    assert l.give_back("o", 1, 5) == 7
    r = summary(l, 5)[0]
    assert (r["scrapped"], r["on_hand"], r["value"]) == (1, 0, 0)


def check_return_errors():
    l = led(("a", 3, 7, "x"))
    raises(KeyError, lambda: l.give_back("o", 1, 0))
    l.reserve("o", "a", 2, 0, 9)
    raises(KeyError, lambda: l.give_back("o", 1, 0))
    l.ship("o", 1)
    raises(ValueError, lambda: l.give_back("o", 3, 1))
    raises(ValueError, lambda: l.give_back("o", 0, 1))
    assert l.available("a", 1) == 1
    l.give_back("o", 2, 1)
    raises(ValueError, lambda: l.give_back("o", 1, 1))


def check_summary():
    l = led(("b", 2, 7, "x", 5), ("a", 3, 2, "y"))
    l.reserve("o", "b", 1, 0, 9)
    assert summary(l, 5) == [
        {"sku": "a", "on_hand": 3, "reserved": 0, "available": 3, "scrapped": 0, "value": 6},
        {"sku": "b", "on_hand": 2, "reserved": 1, "available": 0, "scrapped": 0, "value": 0},
    ]


def same(seed, steps):
    r, a, b, now, n = random.Random(seed), Ledger(), ref_stock.ledger.Ledger(), 0, 0
    for _ in range(steps):
        now += r.choice((0, 0, 1, 2))
        k = r.random()
        s, o, q = r.choice("ab"), r.choice("opqrstuv"), r.randint(1, 6)
        if k < 0.25:
            n += 1
            call = (
                "receive",
                s,
                q,
                r.randint(0, 9),
                f"L{n if r.random() < .95 else 1}",
                r.choice((None, now + r.randint(1, 15))),
            )
        elif k < 0.6:
            call = ("reserve", o, s, q, now, r.randint(1, 12))
        elif k < 0.78:
            call = ("ship", o, now)
        elif k < 0.84:
            call = ("cancel", o, now)
        else:
            call = ("give_back", o, r.randint(1, 3), now)
        got = []
        for x in (a, b):
            try:
                got.append(("ok", getattr(x, call[0])(*call[1:])))
            except (OutOfStock, ref_stock.errors.OutOfStock):
                got.append(("out", None))
            except (KeyError, ValueError) as e:
                got.append((type(e).__name__, None))
        assert got[0] == got[1], (call, got)
        assert summary(a, now) == ref_stock.report.summary(b, now)


def check_random_short():
    [same(i, 25) for i in range(60)]


def check_random_medium():
    [same(i, 80) for i in range(100, 150)]


def check_random_long():
    [same(i, 300) for i in range(200, 220)]
