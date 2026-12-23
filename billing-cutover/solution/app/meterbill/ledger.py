"""The ledger of one account."""
import collections

from meterbill import arith
from meterbill import dates
from meterbill import edition
from meterbill import invoicing
from meterbill import rating

EARLY_PAYMENT_DAYS = 5
EARLY_PAYMENT_BP = 200
EARLY_PAYMENT_MODE = 0
LATE_FEE_GRACE_DAYS = 7
LATE_FEE_PERIOD_DAYS = 30
LATE_FEE_BP = 150
LATE_FEE_MODE = 2
LATE_FEE_MINIMUM_CENTS = 200
LATE_FEE_CAP_BP = 400
SUSPENSION_DAYS = 30
SUSPENSION_CENTS = 6000
REACTIVATION_CENTS = 1000
SILVER_STREAK = 2
GOLD_STREAK = 3

Allocation = collections.namedtuple("Allocation", "day source month amount")


class Book:
    def __init__(self, account_id):
        self.account_id = account_id
        self.first_day = None
        self.plan_on = None
        self.usage_by_month = {}
        self.payments = 0
        self.invoices = []
        self.open = []
        self.rated = {}
        self.credit = 0
        self.allocations = []
        self.fees = []
        self.intervals = []
        self.suspended_days = set()
        self.resumptions = 0
        self.streak = 0
        self.tier = "none"


def amount_to_settle(invoice, day):
    if invoice.settled is not None:
        return 0
    owed = invoice.total - invoice.paid
    if edition.DEPTH >= 3 and day <= invoice.issued + EARLY_PAYMENT_DAYS:
        owed -= arith.scale(invoice.total, EARLY_PAYMENT_BP, 10000, EARLY_PAYMENT_MODE)
    return owed


def _apply(book, amount, day, source):
    for invoice in book.open:
        if amount == 0:
            break
        owed = invoice.total - invoice.paid
        if day <= invoice.issued + EARLY_PAYMENT_DAYS:
            discount = arith.scale(invoice.total, EARLY_PAYMENT_BP, 10000, EARLY_PAYMENT_MODE)
            if amount >= owed - discount:
                invoice.early_discount = discount
                owed -= discount
        applied = min(amount, owed)
        invoice.paid += applied
        invoice.balance = invoice.total - invoice.paid - invoice.early_discount
        amount -= applied
        book.allocations.append(Allocation(day, source, invoice.month, applied))
        if invoice.balance == 0:
            invoice.settled = day
    book.open = [invoice for invoice in book.open if invoice.settled is None]
    return amount


def _streak(invoices):
    count = 0
    for invoice in invoices[::-1]:
        if invoice.settled is None or invoice.settled > invoice.due:
            break
        count += 1
    return count


def _tier(streak):
    if streak >= GOLD_STREAK:
        return "gold"
    if streak >= SILVER_STREAK:
        return "silver"
    return "none"


def _issue(book, catalog, account, month, day):
    depth = edition.DEPTH
    if depth >= 8:
        book.streak = _streak(book.invoices)
        book.tier = _tier(book.streak)
    late_fees = 0
    for fee in book.fees:
        if fee[5] is None:
            fee[5] = month
            late_fees += fee[4]
    reactivation_fees = 0
    if depth >= 7:
        reactivation_fees = book.resumptions * invoicing.REACTIVATION_FEE_CENTS
        book.resumptions = 0
    records = book.usage_by_month.get(month, ())
    if not records and late_fees + reactivation_fees == 0:
        return
    plan_name = book.plan_on(dates.month_end(month))
    lines = []
    if records:
        suspended_days = book.suspended_days if depth >= 7 else ()
        lines = rating.rate_month(catalog, account, plan_name, book.tier, records,
                                  suspended_days)
        book.rated[month] = lines
    invoice = invoicing.assemble(catalog, account, month, plan_name, book.tier,
                                 book.plan_on, lines, late_fees, reactivation_fees)
    book.invoices.append(invoice)
    if invoice.total == 0:
        invoice.settled = day
        return
    book.open.append(invoice)
    if book.credit:
        book.credit = _apply(book, book.credit, day, "credit")


def _assess(book, day):
    for invoice in book.open:
        late = day - invoice.due - LATE_FEE_GRACE_DAYS - 1
        if late < 0 or late % LATE_FEE_PERIOD_DAYS:
            continue
        fee = max(LATE_FEE_MINIMUM_CENTS,
                  arith.scale(invoice.balance, LATE_FEE_BP, 10000, LATE_FEE_MODE))
        fee = min(fee, arith.scale(invoice.total, LATE_FEE_CAP_BP, 10000, 0) - invoice.fees_assessed)
        if fee <= 0:
            continue
        invoice.fees_assessed += fee
        book.fees.append([day, invoice.month, day - invoice.due, invoice.balance, fee, None])


def overdue(book, day):
    cents = 0
    since = None
    for invoice in book.open:
        if day > invoice.due:
            cents += invoice.balance
            if since is None or invoice.due < since:
                since = invoice.due
    return cents, since


def simulate(catalog, account_id, usage, plan_changes, payments, as_of):
    depth = edition.DEPTH
    account = catalog.accounts[account_id]
    book = Book(account_id)

    changes = sorted((change.day, change.id, change.plan) for change in plan_changes)

    def plan_on(day):
        plan = account.signup_plan
        for effective, _, name in changes:
            if effective > day:
                break
            plan = name
        return plan

    book.plan_on = plan_on
    for record in usage:
        book.usage_by_month.setdefault(dates.month_of(record.day), []).append(record)
    if depth < 3:
        payments = ()
    paid_on = {}
    for payment in sorted(payments, key=lambda p: (p.day, p.id)):
        paid_on.setdefault(payment.day, []).append(payment)
    book.payments = len(payments)

    days = [record.day for record in usage] + list(paid_on)
    if not days:
        return book
    first = book.first_day = min(days)
    book.intervals.append(["active", first, None])

    issues = {}
    month = dates.month_of(first)
    while invoicing.issue_day(month) <= as_of:
        issues[invoicing.issue_day(month)] = month
        month = dates.shift_month(month, 1)

    suspended = False
    yesterday = False
    for day in range(first, as_of + 1):
        month = issues.get(day)
        if month is not None:
            _issue(book, catalog, account, month, day)
        for payment in paid_on.get(day, ()):
            left = _apply(book, payment.amount_cents, day, payment.id)
            if left:
                book.credit += left
                book.allocations.append(Allocation(day, payment.id, "", left))
        if not (book.open or suspended or yesterday):
            continue
        if depth >= 5:
            _assess(book, day)
        if depth >= 6:
            cents, since = overdue(book, day)
            if suspended:
                today = True
                if cents <= REACTIVATION_CENTS:
                    suspended = False
            elif cents >= SUSPENSION_CENTS and day - since >= SUSPENSION_DAYS:
                suspended = today = True
            else:
                today = False
            if today:
                book.suspended_days.add(day)
            if today != yesterday:
                book.intervals[-1][2] = day - 1
                book.intervals.append(["suspended" if today else "active", day, None])
                if not today:
                    book.resumptions += 1
            yesterday = today
    return book
