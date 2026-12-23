"""tenant_balances.csv: what each tenant owes."""
from storeroll import chasing
from storeroll import edition

FILENAME = "tenant_balances.csv"


def header():
    columns = ["tenant", "billed_cents", "paid_cents", "early_discount_cents",
               "balance_cents", "credit_cents"]
    if edition.DEPTH >= 5:
        columns += ["not_due_cents", "overdue_recent_cents", "overdue_aged_cents",
                    "overdue_old_cents"]
    return columns


def build(state):
    rows = []
    for account in state.accounts:
        if not account.statements and not account.payments:
            continue
        row = [account.tenant,
               sum(st.total for st in account.statements),
               sum(st.paid for st in account.statements),
               sum(st.early_discount for st in account.statements),
               sum(st.balance for st in account.statements),
               account.credit]
        if edition.DEPTH >= 5:
            row += chasing.ageing(account, state.as_of)
        rows.append(row)
    return rows
