"""Puts a month's charges together into an invoice."""
from meterbill import arith
from meterbill import dates

ISSUE_LAG_DAYS = 4
NET_DAYS = 12
GOLD_EXTRA_DAYS = 6
BASE_FEE_MODE = 2
VOLUME_DISCOUNTS = ((90000, 700), (40000, 400), (15000, 200))
VOLUME_DISCOUNT_MODE = 0
MINIMUM_CHARGE_CENTS = 2500
TAX_MODE = 3
TOTAL_STEP_CENTS = 5
TOTAL_MODE = 2
REACTIVATION_FEE_CENTS = 1500


class Invoice:
    __slots__ = ("month", "account_id", "plan", "tier", "issued", "due", "base_fee",
                 "usage", "suspended_usage", "discount", "minimum_adjustment", "tax",
                 "late_fees", "reactivation_fees", "rounding", "total", "paid",
                 "early_discount", "balance", "settled", "fees_assessed")


def issue_day(month):
    return dates.month_end(month) + ISSUE_LAG_DAYS


def latest_issued_month(as_of):
    month = dates.month_of(as_of)
    while issue_day(month) > as_of:
        month = dates.shift_month(month, -1)
    return month


def base_fee(catalog, plan_on, month):
    first = dates.month_start(month)
    days = dates.month_days(month)
    total = 0
    for day in range(first, first + days):
        total += catalog.plans[plan_on(day)].base_fee_cents
    return arith.scale(total, 1, days, BASE_FEE_MODE)


def volume_discount(usage_cents):
    for threshold, bp in VOLUME_DISCOUNTS:
        if usage_cents >= threshold:
            return arith.scale(usage_cents, bp, 10000, VOLUME_DISCOUNT_MODE)
    return 0


def assemble(catalog, account, month, plan_name, tier, plan_on, lines,
             late_fees, reactivation_fees):
    invoice = Invoice()
    invoice.month = month
    invoice.account_id = account.account_id
    invoice.plan = plan_name
    invoice.tier = tier
    invoice.base_fee = 0
    if lines:
        invoice.base_fee = base_fee(catalog, plan_on, month)
    invoice.usage = sum(line.charge_cents for line in lines)
    invoice.suspended_usage = sum(line.suspended_cents for line in lines)
    invoice.discount = volume_discount(invoice.usage)
    subtotal = (invoice.base_fee + invoice.usage + invoice.suspended_usage
                - invoice.discount)
    invoice.minimum_adjustment = 0
    if lines and subtotal < MINIMUM_CHARGE_CENTS:
        invoice.minimum_adjustment = MINIMUM_CHARGE_CENTS - subtotal
    taxable = subtotal + invoice.minimum_adjustment
    invoice.tax = arith.scale(taxable, catalog.tax_bp[account.region], 10000, TAX_MODE)
    invoice.late_fees = late_fees
    invoice.reactivation_fees = reactivation_fees
    gross = taxable + invoice.tax + late_fees + reactivation_fees
    invoice.total = arith.scale(gross, 1, TOTAL_STEP_CENTS, TOTAL_MODE) * TOTAL_STEP_CENTS
    invoice.rounding = invoice.total - gross
    invoice.issued = issue_day(month)
    invoice.due = invoice.issued + NET_DAYS
    if tier == "gold":
        invoice.due += GOLD_EXTRA_DAYS
    invoice.paid = 0
    invoice.early_discount = 0
    invoice.balance = invoice.total
    invoice.settled = None
    invoice.fees_assessed = 0
    return invoice
