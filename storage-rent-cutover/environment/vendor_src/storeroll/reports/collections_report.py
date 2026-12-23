"""collections.csv: tenants with an overdue balance and the stage reached."""
from storeroll import accounts
from storeroll import chasing
from storeroll import dates

FILENAME = "collections.csv"


def header():
    return ["tenant", "overdue_cents", "oldest_due_date", "days_overdue", "stage"]


def build(state):
    rows = []
    for account in state.accounts:
        cents, since = accounts.overdue(account, state.as_of)
        if cents > 0:
            rows.append([account.tenant, cents, dates.iso(since), state.as_of - since,
                         chasing.stage(account, state.as_of)])
    return rows
