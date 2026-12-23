"""payment_allocations.csv: where every payment and every use of credit went."""
from stockrep import dates

FILENAME = "payment_allocations.csv"


def header():
    return ["event_date", "supplier", "source", "statement_month", "applied_cents"]


def build(book, as_of):
    rows = []
    for account in book.accounts:
        for item in account.allocations:
            rows.append((item.day, account.supplier, item.source, item.month, item.amount))
    rows.sort()
    return [[dates.from_ordinal(row[0])] + list(row[1:]) for row in rows]
