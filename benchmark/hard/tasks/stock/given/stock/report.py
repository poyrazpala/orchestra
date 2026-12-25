def summary(ledger):
    skus = sorted({lot["sku"] for lot in ledger._lots})
    return [{"sku": sku, "available": ledger.available(sku)} for sku in skus]
