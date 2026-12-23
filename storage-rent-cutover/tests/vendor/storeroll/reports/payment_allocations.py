"""payment_allocations.csv: where every payment and every use of credit went."""
from storeroll import dates

FILENAME = "payment_allocations.csv"


def header():
    return ["event_date", "tenant", "source", "statement_month", "applied_cents"]


def build(state):
    rows = []
    for account in state.accounts:
        for item in account.allocations:
            rows.append((item.day, account.tenant, item.source, item.month, item.amount))
    rows.sort()
    return [[dates.iso(row[0])] + list(row[1:]) for row in rows]
