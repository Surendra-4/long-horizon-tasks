"""Prices one account's usage for one month, meter by meter."""
import collections

from meterbill import arith
from meterbill import dates

GRANDFATHER_CUTOFF = (2024, 7, 1)
ALLOWANCE_BONUS_BP = 1500
EGRESS_BLOCK_UNITS = 300
EGRESS_MODE = 1
API_TIERS = ((20000, 10000), (60000, 8500), (None, 7000))
LINE_MODE = 2
SUSPENDED_RATE_BP = 15000
SUSPENDED_MODE = 2
LOYALTY_RATE_BP = {"none": 0, "silver": 300, "gold": 600}
ALERT_LEVELS = ((15000, "excess"), (10000, "limit"), (8000, "notice"))

Line = collections.namedtuple(
    "Line", "meter units allowance_units billable_units charge_cents "
            "suspended_units suspended_cents")


def allowance(account, plan, meter):
    units = plan.included_units[meter]
    if account.signup_day < dates.day_number(*GRANDFATHER_CUTOFF):
        units += arith.scale(units, ALLOWANCE_BONUS_BP, 10000, 0)
    return units


def measure(meter, records, suspended_days):
    normal = 0
    suspended = 0
    if meter == "storage":
        peaks = {}
        for record in records:
            if record.units > peaks.get(record.day, 0):
                peaks[record.day] = record.units
        for day, peak in peaks.items():
            if day in suspended_days:
                suspended += peak
            else:
                normal += peak
    else:
        for record in records:
            if record.day in suspended_days:
                suspended += record.units
            else:
                normal += record.units
    return normal, suspended


def price_units(units):
    priced = 0
    start = 0
    for limit, bp in API_TIERS:
        if limit is None or units <= limit:
            priced += (units - start) * bp
            break
        priced += (limit - start) * bp
        start = limit
    return priced


def rate_month(catalog, account, plan_name, tier, records, suspended_days):
    plan = catalog.plans[plan_name]
    by_meter = {meter: [] for meter in catalog.meters}
    for record in records:
        by_meter[record.meter].append(record)
    factor_bp = 10000 - LOYALTY_RATE_BP[tier]
    lines = []
    for meter in catalog.meters:
        normal, suspended = measure(meter, by_meter[meter], suspended_days)
        allowed = allowance(account, plan, meter)
        billable = max(0, normal - allowed)
        if meter == "egress":
            billable = arith.scale(billable, 1, EGRESS_BLOCK_UNITS, EGRESS_MODE) * EGRESS_BLOCK_UNITS
        if meter == "api":
            priced = price_units(billable)
        else:
            priced = billable * 10000
        rate = plan.rate_cents_per_1000_units[meter]
        charge = arith.scale(priced * rate, factor_bp, 1000 * 10000 * 10000, LINE_MODE)
        extra = arith.scale(suspended * rate, SUSPENDED_RATE_BP, 1000 * 10000, SUSPENDED_MODE)
        lines.append(Line(meter, normal, allowed, billable, charge, suspended, extra))
    return lines


def alert_level(units, allowed):
    for bp, name in ALERT_LEVELS:
        if units * 10000 >= allowed * bp:
            return name
    return None
