"""supplier_statements.csv: every statement issued so far."""
from stockrep import dates
from stockrep import edition

FILENAME = "supplier_statements.csv"


def header():
    depth = edition.DEPTH
    columns = ["month", "supplier", "issue_date", "due_date", "goods_cents"]
    if depth >= 8:
        columns += ["on_stop_goods_cents"]
    if depth >= 6:
        columns += ["late_charge_cents"]
    if depth >= 7:
        columns += ["reinstatement_fee_cents"]
    columns += ["rounding_cents", "total_cents"]
    if depth >= 4:
        columns += ["paid_cents", "early_discount_cents", "balance_cents", "settled_date"]
    return columns


def build(book, as_of):
    depth = edition.DEPTH
    rows = []
    for account in book.accounts:
        for st in account.statements:
            row = [st.month, st.supplier, dates.from_ordinal(st.issued),
                   dates.from_ordinal(st.due), st.goods]
            if depth >= 8:
                row += [st.on_stop_goods]
            if depth >= 6:
                row += [st.late_charges]
            if depth >= 7:
                row += [st.reinstatement_fees]
            row += [st.rounding, st.total]
            if depth >= 4:
                settled = "" if st.settled is None else dates.from_ordinal(st.settled)
                row += [st.paid, st.early_discount, st.balance, settled]
            rows.append(row)
    rows.sort(key=lambda row: (row[0], row[1]))
    return rows
