from stock.errors import OutOfStock


class Ledger:
    """Stock in lots with expiry dates, reservations and returns."""

    def __init__(self):
        self.lots = {}  # lot_id -> sku, qty, cost, expires; in the order of receipt
        self.scrapped = {}  # sku -> units
        self._reserved = {}  # order_id -> sku, picks, until
        self._shipped = {}  # order_id -> [lot_id, units] in the order of use

    def receive(self, sku, qty, unit_cost, lot_id, expires=None):
        if qty <= 0 or unit_cost < 0 or lot_id in self.lots:
            raise ValueError("lot")
        self.lots[lot_id] = {"sku": sku, "qty": qty, "cost": unit_cost, "expires": expires}

    def usable(self, lot_id, now):
        expires = self.lots[lot_id]["expires"]
        return expires is None or now < expires

    def held(self, now, without=None):
        """Units in active reservations for each lot, leaving out the order `without`."""
        units = {}
        for order_id, reservation in self._reserved.items():
            if order_id != without and now < reservation["until"]:
                for lot_id, part in reservation["picks"]:
                    units[lot_id] = units.get(lot_id, 0) + part
        return units

    def available(self, sku, now):
        held = self.held(now)
        return sum(
            lot["qty"] - held.get(lot_id, 0)
            for lot_id, lot in self.lots.items()
            if lot["sku"] == sku and self.usable(lot_id, now)
        )

    def _pick(self, sku, qty, now, held):
        """Free units in picking order as (lot_id, units), or None if there are not enough."""
        lots = [lot_id for lot_id, lot in self.lots.items() if lot["sku"] == sku and self.usable(lot_id, now)]
        lots.sort(
            key=lambda lot_id: (self.lots[lot_id]["expires"] is None, self.lots[lot_id]["expires"] or 0)
        )
        picks = []
        for lot_id in lots:
            part = min(qty, self.lots[lot_id]["qty"] - held.get(lot_id, 0))
            if part > 0:
                picks.append((lot_id, part))
                qty -= part
        return None if qty else picks

    def reserve(self, order_id, sku, qty, now, ttl):
        if qty <= 0 or ttl <= 0 or order_id in self._shipped:
            raise ValueError("reservation")
        picks = self._pick(sku, qty, now, self.held(now, without=order_id))
        if picks is None:
            return False
        self._reserved[order_id] = {"sku": sku, "picks": picks, "until": now + ttl}
        return True

    def _active(self, order_id, now):
        return order_id in self._reserved and now < self._reserved[order_id]["until"]

    def ship(self, order_id, now):
        if not self._active(order_id, now):
            raise KeyError(order_id)
        reservation = self._reserved[order_id]
        picks = [(lot_id, part) for lot_id, part in reservation["picks"] if self.usable(lot_id, now)]
        lost = sum(part for lot_id, part in reservation["picks"] if not self.usable(lot_id, now))
        if lost:
            more = self._pick(reservation["sku"], lost, now, self.held(now))
            if more is None:
                raise OutOfStock(order_id)
            picks += more
        del self._reserved[order_id]
        for lot_id, part in picks:
            self.lots[lot_id]["qty"] -= part
        self._shipped[order_id] = [list(pick) for pick in picks]
        return sum(part * self.lots[lot_id]["cost"] for lot_id, part in picks)

    def cancel(self, order_id, now):
        active = self._active(order_id, now)
        self._reserved.pop(order_id, None)
        return active

    def give_back(self, order_id, qty, now):
        if order_id not in self._shipped:
            raise KeyError(order_id)
        shipped = self._shipped[order_id]
        if qty <= 0 or qty > sum(part for _, part in shipped):
            raise ValueError("units")
        cost = 0
        while qty:
            lot_id, units = shipped[-1]
            lot, part = self.lots[lot_id], min(units, qty)
            if self.usable(lot_id, now):
                lot["qty"] += part
            else:
                self.scrapped[lot["sku"]] = self.scrapped.get(lot["sku"], 0) + part
            cost += part * lot["cost"]
            qty -= part
            shipped[-1][1] -= part
            if not shipped[-1][1]:
                shipped.pop()
        return cost
