"""The account of each tenant: statements, payments, late fees and overlocks."""
import collections

from storeroll import arith
from storeroll import dates
from storeroll import edition
from storeroll import leases as lease_rules
from storeroll import statements

EARLY_DAYS = 6
EARLY_BP = 250
EARLY_MODE = 1
FEE_GRACE_DAYS = 3
FEE_EVERY_DAYS = 30
FEE_BP = 500
FEE_MODE = 3
FEE_MINIMUM_CENTS = 1000
FEE_CAP_BP = 1500
LOCK_DAYS = 15
LOCK_CENTS = 13500
RELEASE_CENTS = 2500

Allocation = collections.namedtuple("Allocation", "day source month amount")


class Account(object):
    def __init__(self, tenant):
        self.tenant = tenant
        self.first_day = None
        self.payments = 0
        self.statements = []
        self.open = []
        self.credit = 0
        self.allocations = []
        self.fees = []
        self.intervals = []
        self.locked_days = set()
        self.removals = 0


def amount_to_settle(statement, day):
    if statement.settled is not None:
        return 0
    owed = statement.total - statement.paid
    if edition.DEPTH >= 4 and day <= statement.issued + EARLY_DAYS:
        owed -= arith.scale(statement.total, EARLY_BP, 10000, EARLY_MODE)
    return owed


def _apply(account, amount, day, source):
    for statement in account.open:
        if amount == 0:
            break
        owed = statement.total - statement.paid
        if day <= statement.issued + EARLY_DAYS:
            discount = arith.scale(statement.total, EARLY_BP, 10000, EARLY_MODE)
            if amount >= owed - discount:
                statement.early_discount = discount
                owed -= discount
        applied = min(amount, owed)
        statement.paid += applied
        statement.balance = statement.total - statement.paid - statement.early_discount
        amount -= applied
        account.allocations.append(Allocation(day, source, statement.month, applied))
        if statement.balance == 0:
            statement.settled = day
    account.open = [statement for statement in account.open if statement.settled is None]
    return amount


def _issue(account, month, day, rent_of, held_on):
    depth = edition.DEPTH
    late_fees = 0
    for fee in account.fees:
        if fee[5] is None:
            fee[5] = month
            late_fees += fee[4]
    removal_fees = 0
    if depth >= 7:
        removal_fees = account.removals * statements.REMOVAL_FEE_CENTS
        account.removals = 0
    rent = rent_of(month)
    if rent is None and late_fees + removal_fees == 0:
        return
    unit_days = 0
    if depth >= 8:
        for locked in range(dates.month_start(month), dates.month_end(month) + 1):
            if locked in account.locked_days:
                unit_days += held_on(locked)
    statement = statements.assemble(account.tenant, month, rent or 0, unit_days, late_fees,
                                    removal_fees)
    account.statements.append(statement)
    if statement.total == 0:
        statement.settled = day
        return
    account.open.append(statement)
    if account.credit:
        account.credit = _apply(account, account.credit, day, "credit")


def _assess(account, day):
    for statement in account.open:
        late = day - statement.due - FEE_GRACE_DAYS - 1
        if late < 0 or late % FEE_EVERY_DAYS:
            continue
        fee = max(FEE_MINIMUM_CENTS, arith.scale(statement.balance, FEE_BP, 10000, FEE_MODE))
        fee = min(fee, arith.scale(statement.total, FEE_CAP_BP, 10000, 0) - statement.fees_assessed)
        if fee <= 0:
            continue
        statement.fees_assessed += fee
        account.fees.append([day, statement.month, day - statement.due, statement.balance, fee, None])


def overdue(account, day):
    cents = 0
    since = None
    for statement in account.open:
        if day > statement.due:
            cents += statement.balance
            if since is None or statement.due < since:
                since = statement.due
    return cents, since


def simulate(tenant, tenant_leases, payments, as_of):
    """tenant_leases: the leases of this tenant; payments: loader.Payment."""
    depth = edition.DEPTH
    account = Account(tenant)
    if depth < 4:
        payments = ()
    paid_on = {}
    for payment in sorted(payments, key=lambda p: (p.day, p.id)):
        paid_on.setdefault(payment.day, []).append(payment)
    account.payments = len(payments)

    days = [lease.start for lease in tenant_leases if lease.start <= as_of] + list(paid_on)
    if not days:
        return account
    first = account.first_day = min(days)
    account.intervals.append(["active", first, None])

    def rent_of(month):
        lines = [lease_rules.line(lease, month, as_of) for lease in tenant_leases]
        lines = [item for item in lines if item is not None]
        if not lines:
            return None
        return sum(item.total for item in lines)

    def held_on(day):
        return sum(1 for lease in tenant_leases if lease_rules.occupied_on(lease, day))

    runs = {}
    month = dates.month_of(first)
    while statements.run_day(month) <= as_of:
        runs[statements.run_day(month)] = month
        month = dates.shift_month(month, 1)

    locked = False
    yesterday = False
    for day in range(first, as_of + 1):
        month = runs.get(day)
        if month is not None:
            _issue(account, month, day, rent_of, held_on)
        if depth >= 6:
            _assess(account, day)
        for payment in paid_on.get(day, ()):
            left = _apply(account, payment.amount_cents, day, payment.id)
            if left:
                account.credit += left
                account.allocations.append(Allocation(day, payment.id, "", left))
        if not (account.open or locked or yesterday):
            continue
        if depth >= 7:
            cents, since = overdue(account, day)
            if locked:
                today = True
                if cents <= RELEASE_CENTS:
                    locked = False
            elif cents >= LOCK_CENTS and day - since >= LOCK_DAYS:
                locked = True
                today = False
            else:
                today = False
            if today:
                account.locked_days.add(day)
            if today != yesterday:
                account.intervals[-1][2] = day - 1
                account.intervals.append(["overlocked" if today else "active", day, None])
                if not today:
                    account.removals += 1
            yesterday = today
    return account


def run(all_leases, payments, facility, as_of):
    by_tenant = {}
    for lease in all_leases:
        by_tenant.setdefault(lease.tenant, []).append(lease)
    paid = {}
    if edition.DEPTH >= 4:
        for payment in payments:
            if payment.tenant in facility.tenants:
                paid.setdefault(payment.tenant, []).append(payment)
    found = []
    for tenant in sorted(set(by_tenant) | set(paid)):
        account = simulate(tenant, by_tenant.get(tenant, ()), paid.get(tenant, ()), as_of)
        if account.first_day is not None:
            found.append(account)
    return found
