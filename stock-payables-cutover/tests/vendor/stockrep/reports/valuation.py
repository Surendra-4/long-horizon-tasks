"""valuation.csv: value of the stock on hand at its book cost."""

FILENAME = "valuation.csv"
HEADER = ["warehouse", "sku", "value_cents"]


def build(book, as_of):
    return [[item.warehouse, item.sku, item.value_cents()] for item, _quantity in book.stocked()]


def header():
    return list(HEADER)
