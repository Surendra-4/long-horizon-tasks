"""on_hand.csv: units on hand per warehouse and SKU."""

FILENAME = "on_hand.csv"
HEADER = ["warehouse", "sku", "quantity"]


def build(book, as_of):
    return [[item.warehouse, item.sku, quantity] for item, quantity in book.stocked()]


def header():
    return list(HEADER)
