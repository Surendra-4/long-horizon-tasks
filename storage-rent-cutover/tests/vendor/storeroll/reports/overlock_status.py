"""overlock_status.csv: the account status history of every tenant."""
from storeroll import dates

FILENAME = "overlock_status.csv"


def header():
    return ["tenant", "status", "from_date", "to_date"]


def build(state):
    rows = []
    for account in state.accounts:
        for status, first, last in account.intervals:
            rows.append([account.tenant, status, dates.iso(first),
                         "" if last is None else dates.iso(last)])
    return rows
