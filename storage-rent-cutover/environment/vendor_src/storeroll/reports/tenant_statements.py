"""tenant_statements.csv: every statement issued so far."""
from storeroll import dates
from storeroll import edition

FILENAME = "tenant_statements.csv"


def header():
    depth = edition.DEPTH
    columns = ["month", "tenant", "issue_date", "due_date", "rent_cents"]
    if depth >= 8:
        columns += ["overlock_cents"]
    if depth >= 6:
        columns += ["late_fee_cents"]
    if depth >= 7:
        columns += ["removal_fee_cents"]
    columns += ["rounding_cents", "total_cents"]
    if depth >= 4:
        columns += ["paid_cents", "early_discount_cents", "balance_cents", "settled_date"]
    return columns


def build(state):
    depth = edition.DEPTH
    rows = []
    for account in state.accounts:
        for st in account.statements:
            row = [st.month, st.tenant, dates.iso(st.issued), dates.iso(st.due), st.rent]
            if depth >= 8:
                row += [st.overlock]
            if depth >= 6:
                row += [st.late_fees]
            if depth >= 7:
                row += [st.removal_fees]
            row += [st.rounding, st.total]
            if depth >= 4:
                row += [st.paid, st.early_discount, st.balance,
                        "" if st.settled is None else dates.iso(st.settled)]
            rows.append(row)
    rows.sort(key=lambda row: (row[0], row[1]))
    return rows
