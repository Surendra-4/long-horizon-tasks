"""Who holds which unit, and the monthly rent of every lease."""
import collections

from storeroll import arith
from storeroll import dates

KIND_ORDER = {"OUT": 0, "IN": 1}
OCCUPANCY_MODE = 2
PRORATE_MODE = 0
FIRST_MONTH_BP = 5000
FIRST_MONTH_MODE = 2
MINIMUM_RENT_CENTS = 1500
ADMIN_FEE_CENTS = 2200
PROTECTION_CENTS = 900
REVIEW_MONTHS = 3
INCREASE_BP = 700
INCREASE_MODE = 2

Line = collections.namedtuple(
    "Line", "month tenant unit days rent discount minimum protection admin total")


class Lease(object):
    __slots__ = ("tenant", "unit", "start", "end", "rent", "transfer")

    def __init__(self, tenant, unit, start, rent, transfer):
        self.tenant = tenant
        self.unit = unit
        self.start = start
        self.end = None
        self.rent = rent
        self.transfer = transfer


def build(rentals, facility):
    """Leases in the order they began."""
    held = {}
    leases = []
    moved_out = set()
    ordered = sorted(rentals, key=lambda r: (r.day, KIND_ORDER[r.kind], r.id))
    for rental in ordered:
        if rental.unit not in facility.units or rental.tenant not in facility.tenants:
            continue
        lease = held.get(rental.unit)
        if rental.kind == "OUT":
            if lease is not None and lease.tenant == rental.tenant:
                lease.end = rental.day
                del held[rental.unit]
                moved_out.add((rental.tenant, rental.day))
        elif lease is None:
            lease = Lease(rental.tenant, rental.unit, rental.day, rental.rent_cents,
                          (rental.tenant, rental.day) in moved_out)
            held[rental.unit] = lease
            leases.append(lease)
    return leases


def occupied_on(lease, day):
    return lease.start <= day and (lease.end is None or day < lease.end)


def occupancy(leases, facility, day):
    counts = {name: 0 for name in facility.size_classes}
    totals = {name: 0 for name in facility.size_classes}
    for unit in facility.units.values():
        totals[unit.size_class] += 1
    for lease in leases:
        if occupied_on(lease, day):
            counts[facility.units[lease.unit].size_class] += 1
    rows = []
    for name in facility.size_classes:
        share = arith.scale(counts[name], 10000, totals[name], OCCUPANCY_MODE)
        rows.append((name, totals[name], counts[name], totals[name] - counts[name], share))
    return rows


def first_full_month(lease):
    month = dates.month_of(lease.start)
    if lease.start == dates.month_start(month):
        return month
    return dates.shift_month(month, 1)


def line(lease, month, as_of):
    first = max(lease.start, dates.month_start(month))
    last = min(dates.month_end(month), as_of)
    if lease.end is not None:
        last = min(last, lease.end - 1)
    days = last - first + 1
    if days <= 0:
        return None
    start_month = dates.month_of(lease.start)
    rent = lease.rent
    if dates.months_between(start_month, month) > REVIEW_MONTHS:
        rent = arith.scale(rent, 10000 + INCREASE_BP, 10000, INCREASE_MODE)
    length = dates.month_days(month)
    if days < length:
        rent = arith.scale(rent * days, 1, length, PRORATE_MODE)
    discount = 0
    if not lease.transfer and month == first_full_month(lease):
        discount = arith.scale(rent, FIRST_MONTH_BP, 10000, FIRST_MONTH_MODE)
    minimum = max(0, MINIMUM_RENT_CENTS - (rent - discount))
    admin = 0
    if not lease.transfer and month == start_month:
        admin = ADMIN_FEE_CENTS
    total = rent - discount + minimum + PROTECTION_CENTS + admin
    return Line(month, lease.tenant, lease.unit, days, rent, discount, minimum,
                PROTECTION_CENTS, admin, total)


def month_lines(leases, month, as_of):
    found = []
    for lease in leases:
        item = line(lease, month, as_of)
        if item is not None:
            found.append(item)
    found.sort(key=lambda item: (item.tenant, item.unit))
    return found


def units_held(leases, tenant, day):
    return sum(1 for lease in leases if lease.tenant == tenant and occupied_on(lease, day))
