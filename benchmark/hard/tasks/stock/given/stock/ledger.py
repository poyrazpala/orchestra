from stock.errors import OutOfStock


class Ledger:
    """Stock in lots. Every lot has its own unit cost in cents."""

    def __init__(self):
        self._lots = []

    def receive(self, sku, qty, unit_cost):
        self._lots.append({"sku": sku, "qty": qty, "cost": unit_cost})

    def available(self, sku):
        return sum(lot["qty"] for lot in self._lots if lot["sku"] == sku)

    def ship(self, sku, qty):
        """Take units from the oldest lots and return their cost."""
        if self.available(sku) < qty:
            raise OutOfStock(sku)
        cost = 0
        for lot in self._lots:
            if lot["sku"] == sku and qty:
                part = min(qty, lot["qty"])
                lot["qty"] -= part
                qty -= part
                cost += part * lot["cost"]
        return cost
