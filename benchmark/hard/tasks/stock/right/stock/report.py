def summary(ledger, now):
    held, rows = ledger.held(now), []
    for sku in sorted({lot["sku"] for lot in ledger.lots.values()}):
        lots = {lot_id: lot for lot_id, lot in ledger.lots.items() if lot["sku"] == sku}
        rows.append(
            {
                "sku": sku,
                "on_hand": sum(lot["qty"] for lot in lots.values()),
                "reserved": sum(held.get(lot_id, 0) for lot_id in lots),
                "available": ledger.available(sku, now),
                "scrapped": ledger.scrapped.get(sku, 0),
                "value": sum(
                    lot["qty"] * lot["cost"] for lot_id, lot in lots.items() if ledger.usable(lot_id, now)
                ),
            }
        )
    return rows
