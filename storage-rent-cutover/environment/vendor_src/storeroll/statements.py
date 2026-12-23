"""The monthly tenant statement."""
from storeroll import arith
from storeroll import dates

RUN_LAG_DAYS = 7
TERMS_DAYS = 14
STEP_CENTS = 20
STEP_MODE = 2
OVERLOCK_DAY_CENTS = 450
REMOVAL_FEE_CENTS = 3500


class Statement(object):
    __slots__ = ("month", "tenant", "issued", "due", "rent", "overlock", "late_fees",
                 "removal_fees", "rounding", "total", "paid", "early_discount", "balance",
                 "settled", "fees_assessed")


def run_day(month):
    return dates.month_end(month) + RUN_LAG_DAYS


def latest_run_month(as_of):
    month = dates.month_of(as_of)
    while run_day(month) > as_of:
        month = dates.shift_month(month, -1)
    return month


def assemble(tenant, month, rent, overlock_unit_days, late_fees, removal_fees):
    statement = Statement()
    statement.month = month
    statement.tenant = tenant
    statement.rent = rent
    statement.overlock = overlock_unit_days * OVERLOCK_DAY_CENTS
    statement.late_fees = late_fees
    statement.removal_fees = removal_fees
    gross = rent + statement.overlock + late_fees + removal_fees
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
