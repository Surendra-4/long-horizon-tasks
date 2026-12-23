"""top_suppliers.csv: the largest statements of the latest statement run."""
from stockrep import accounts
from stockrep import chasing
from stockrep import dates
from stockrep import edition
from stockrep import statements

FILENAME = "top_suppliers.csv"
LIMIT = 5


def header():
    return ["rank", "supplier", "total_cents"]


def build(book, as_of):
    day = dates.to_ordinal(as_of)
    month = statements.latest_run_month(day)
    ranked = []
    for account in book.accounts:
        if edition.DEPTH >= 5 and chasing.stage(account, day) != "none":
            continue
        for st in account.statements:
            if st.month == month:
                ranked.append((-st.total, account.supplier))
    ranked.sort()
    return [[position, supplier, -total]
            for position, (total, supplier) in enumerate(ranked[:LIMIT], start=1)]
