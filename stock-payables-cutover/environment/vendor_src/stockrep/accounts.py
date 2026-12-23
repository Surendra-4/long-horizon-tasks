"""The account kept with each supplier: statements, payments, late charges and stops."""
import collections

from stockrep import arith
from stockrep import dates
from stockrep import edition
from stockrep import statements

EARLY_DAYS = 9
EARLY_BP = 140
EARLY_MODE = 2
CHARGE_GRACE_DAYS = 10
CHARGE_EVERY_DAYS = 31
CHARGE_BP = 110
CHARGE_MODE = 1
CHARGE_MINIMUM_CENTS = 1500
CHARGE_CAP_BP = 300
STOP_DAYS = 21
STOP_CENTS = 48000
RELEASE_CENTS = 9500

Allocation = collections.namedtuple("Allocation", "day source month amount")


class Account(object):
    def __init__(self, supplier):
        self.supplier = supplier
        self.first_day = None
        self.goods_by_month = {}
        self.payments = 0
        self.statements = []
        self.open = []
        self.credit = 0
        self.allocations = []
        self.charges = []
        self.intervals = []
        self.on_stop_days = set()
        self.reinstatements = 0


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


def _issue(account, month, day):
    depth = edition.DEPTH
    late_charges = 0
    for charge in account.charges:
        if charge[5] is None:
            charge[5] = month
            late_charges += charge[4]
    reinstatement_fees = 0
    if depth >= 7:
        reinstatement_fees = account.reinstatements * statements.REINSTATEMENT_CENTS
        account.reinstatements = 0
    receipts = account.goods_by_month.get(month, ())
    if not receipts and late_charges + reinstatement_fees == 0:
        return
    on_stop_days = account.on_stop_days if depth >= 8 else ()
    goods, on_stop_goods = statements.goods_cents(receipts, on_stop_days)
    statement = statements.assemble(account.supplier, month, goods, on_stop_goods,
                                    late_charges, reinstatement_fees)
    account.statements.append(statement)
    if statement.total == 0:
        statement.settled = day
        return
    account.open.append(statement)
    if account.credit:
        account.credit = _apply(account, account.credit, day, "credit")


def _assess(account, day):
    for statement in account.open:
        late = day - statement.due - CHARGE_GRACE_DAYS - 1
        if late < 0 or late % CHARGE_EVERY_DAYS:
            continue
        charge = max(CHARGE_MINIMUM_CENTS,
                     arith.scale(statement.balance, CHARGE_BP, 10000, CHARGE_MODE))
        charge = min(charge, arith.scale(statement.total, CHARGE_CAP_BP, 10000, 0)
                     - statement.fees_assessed)
        if charge <= 0:
            continue
        statement.fees_assessed += charge
        account.charges.append([day, statement.month, day - statement.due, statement.balance,
                                charge, None])


def overdue(account, day):
    cents = 0
    since = None
    for statement in account.open:
        if day > statement.due:
            cents += statement.balance
            if since is None or statement.due < since:
                since = statement.due
    return cents, since


def simulate(supplier, receipts, payments, as_of):
    """receipts: (day, cents) of the goods received; payments: loader.Payment."""
    depth = edition.DEPTH
    account = Account(supplier)
    for day, cents in receipts:
        if day <= as_of:
            account.goods_by_month.setdefault(dates.month_of_ordinal(day), []).append((day, cents))
    if depth < 4:
        payments = ()
    paid_on = {}
    for payment in sorted(payments, key=lambda p: (p.day, p.id)):
        paid_on.setdefault(payment.day, []).append(payment)
    account.payments = len(payments)

    days = [day for day, _ in receipts if day <= as_of] + list(paid_on)
    if not days:
        return account
    first = account.first_day = min(days)
    account.intervals.append(["active", first, None])

    runs = {}
    month = dates.month_of_ordinal(first)
    while statements.run_day(month) <= as_of:
        runs[statements.run_day(month)] = month
        month = dates.shift_month(month, 1)

    stopped = False
    yesterday = False
    for day in range(first, as_of + 1):
        month = runs.get(day)
        if month is not None:
            _issue(account, month, day)
        for payment in paid_on.get(day, ()):
            left = _apply(account, payment.amount_cents, day, payment.id)
            if left:
                account.credit += left
                account.allocations.append(Allocation(day, payment.id, "", left))
        if not (account.open or stopped or yesterday):
            continue
        if depth >= 6:
            _assess(account, day)
        if depth >= 7:
            cents, since = overdue(account, day)
            if stopped:
                today = True
                if cents <= RELEASE_CENTS:
                    stopped = False
            elif cents >= STOP_CENTS and day - since >= STOP_DAYS:
                stopped = today = True
            else:
                today = False
            if today:
                account.on_stop_days.add(day)
            if today != yesterday:
                account.intervals[-1][2] = day - 1
                account.intervals.append(["on_stop" if today else "active", day, None])
                if not today:
                    account.reinstatements += 1
            yesterday = today
    return account


def run(received, payments, ref, as_of):
    by_supplier = {}
    for item in received:
        by_supplier.setdefault(item.supplier, []).append((item.day, item.cents))
    paid = {}
    if edition.DEPTH >= 4:
        for payment in payments:
            if payment.supplier in ref.suppliers:
                paid.setdefault(payment.supplier, []).append(payment)
    found = []
    for supplier in sorted(set(by_supplier) | set(paid)):
        account = simulate(supplier, by_supplier.get(supplier, ()), paid.get(supplier, ()), as_of)
        if account.first_day is not None:
            found.append(account)
    return found
