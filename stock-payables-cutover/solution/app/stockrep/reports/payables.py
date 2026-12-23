"""payables.csv: what is owed to each supplier."""
from stockrep import chasing
from stockrep import dates
from stockrep import edition

FILENAME = "payables.csv"


def header():
    columns = ["supplier", "billed_cents", "paid_cents", "early_discount_cents",
               "balance_cents", "credit_cents"]
    if edition.DEPTH >= 5:
        columns += ["not_due_cents", "overdue_recent_cents", "overdue_aged_cents",
                    "overdue_old_cents"]
    return columns


def build(book, as_of):
    day = dates.to_ordinal(as_of)
    rows = []
    for account in book.accounts:
        if not account.statements and not account.payments:
            continue
        row = [account.supplier,
               sum(st.total for st in account.statements),
               sum(st.paid for st in account.statements),
               sum(st.early_discount for st in account.statements),
               sum(st.balance for st in account.statements),
               account.credit]
        if edition.DEPTH >= 5:
            row += chasing.ageing(account, day)
        rows.append(row)
    return rows
