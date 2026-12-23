"""lot_ledger.csv: the lots on hand."""

FILENAME = "lot_ledger.csv"
HEADER = ["warehouse", "sku", "lot_date", "unit_cost_cents", "quantity"]


def build(book, as_of):
    merged = {}
    for item in book.items.values():
        for lot in item.lots:
            key = (item.warehouse, item.sku, lot.date, lot.cost)
            merged[key] = merged.get(key, 0) + lot.qty
    return [list(key) + [merged[key]] for key in sorted(merged)]


def header():
    return list(HEADER)
