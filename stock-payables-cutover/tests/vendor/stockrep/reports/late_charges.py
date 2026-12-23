"""late_charges.csv: every late charge and the statement that bills it."""
from stockrep import dates

FILENAME = "late_charges.csv"


def header():
    return ["charged_date", "supplier", "statement_month", "days_overdue",
            "open_balance_cents", "charge_cents", "billed_month"]


def build(book, as_of):
    rows = []
    for account in book.accounts:
        for day, month, days, balance, charge, billed in account.charges:
            rows.append((day, account.supplier, month, days, balance, charge, billed or ""))
    rows.sort()
    return [[dates.from_ordinal(row[0])] + list(row[1:]) for row in rows]
