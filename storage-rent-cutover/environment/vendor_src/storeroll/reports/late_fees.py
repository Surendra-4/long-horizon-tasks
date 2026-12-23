"""late_fees.csv: every late fee and the statement that bills it."""
from storeroll import dates

FILENAME = "late_fees.csv"


def header():
    return ["assessed_date", "tenant", "statement_month", "days_overdue",
            "open_balance_cents", "fee_cents", "billed_month"]


def build(state):
    rows = []
    for account in state.accounts:
        for day, month, days, balance, fee, billed in account.fees:
            rows.append((day, account.tenant, month, days, balance, fee, billed or ""))
    rows.sort()
    return [[dates.iso(row[0])] + list(row[1:]) for row in rows]
