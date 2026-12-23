"""top_tenants.csv: the largest statements of the latest statement run."""
from storeroll import chasing
from storeroll import edition
from storeroll import statements

FILENAME = "top_tenants.csv"
LIMIT = 6


def header():
    return ["rank", "tenant", "total_cents"]


def build(state):
    month = statements.latest_run_month(state.as_of)
    ranked = []
    for account in state.accounts:
        if edition.DEPTH >= 5 and chasing.stage(account, state.as_of) != "none":
            continue
        for st in account.statements:
            if st.month == month:
                ranked.append((-st.total, account.tenant))
    ranked.sort()
    return [[position, tenant, -total]
            for position, (total, tenant) in enumerate(ranked[:LIMIT], start=1)]
