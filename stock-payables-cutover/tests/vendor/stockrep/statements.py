"""The monthly supplier statement."""
from stockrep import arith
from stockrep import dates

RUN_LAG_DAYS = 5
TERMS_DAYS = 24
STEP_CENTS = 25
STEP_MODE = 2
ON_STOP_BP = 11500
ON_STOP_MODE = 2
REINSTATEMENT_CENTS = 4500


class Statement(object):
    __slots__ = ("month", "supplier", "issued", "due", "goods", "on_stop_goods",
                 "late_charges", "reinstatement_fees", "rounding", "total", "paid",
                 "early_discount", "balance", "settled", "fees_assessed")


def run_day(month):
    return dates.month_last(month) + RUN_LAG_DAYS


def latest_run_month(as_of):
    month = dates.month_of_ordinal(as_of)
    while run_day(month) > as_of:
        month = dates.shift_month(month, -1)
    return month


def goods_cents(receipts, on_stop_days):
    normal = 0
    stopped = 0
    for day, cents in receipts:
        if day in on_stop_days:
            stopped += cents
        else:
            normal += cents
    return normal, arith.scale(stopped, ON_STOP_BP, 10000, ON_STOP_MODE)


def assemble(supplier, month, goods, on_stop_goods, late_charges, reinstatement_fees):
    statement = Statement()
    statement.month = month
    statement.supplier = supplier
    statement.goods = goods
    statement.on_stop_goods = on_stop_goods
    statement.late_charges = late_charges
    statement.reinstatement_fees = reinstatement_fees
    gross = goods + on_stop_goods + late_charges + reinstatement_fees
    statement.total = arith.scale(gross, 1, STEP_CENTS, STEP_MODE) * STEP_CENTS
    statement.rounding = statement.total - gross
    statement.issued = run_day(month)
    statement.due = statement.issued + TERMS_DAYS
    statement.paid = 0
    statement.early_discount = 0
    statement.balance = statement.total
    statement.settled = None
    statement.fees_assessed = 0
    return statement
