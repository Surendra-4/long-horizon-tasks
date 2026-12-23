"""supplier_status.csv: the account status history of every supplier."""
from stockrep import dates

FILENAME = "supplier_status.csv"


def header():
    return ["supplier", "status", "from_date", "to_date"]


def build(book, as_of):
    rows = []
    for account in book.accounts:
        for status, first, last in account.intervals:
            rows.append([account.supplier, status, dates.from_ordinal(first),
                         "" if last is None else dates.from_ordinal(last)])
    return rows
