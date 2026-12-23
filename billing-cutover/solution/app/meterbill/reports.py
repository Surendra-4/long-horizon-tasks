"""Builds every report table from the current records."""
from meterbill import activity
from meterbill import dates
from meterbill import dunning
from meterbill import edition
from meterbill import invoicing
from meterbill import ledger
from meterbill import rating

RATED_MONTHS = 3
TOP_LIMIT = 10


def _books(feeds, catalog, as_of):
    usage = {}
    for record in feeds.usage:
        usage.setdefault(record.account_id, []).append(record)
    changes = {}
    for change in feeds.plan_changes:
        changes.setdefault(change.account_id, []).append(change)
    payments = {}
    if edition.DEPTH >= 3:
        for payment in feeds.payments:
            payments.setdefault(payment.account_id, []).append(payment)
    books = []
    for account_id in sorted(set(usage) | set(payments)):
        book = ledger.simulate(catalog, account_id, usage.get(account_id, ()),
                               changes.get(account_id, ()),
                               payments.get(account_id, ()), as_of)
        if book.first_day is not None:
            books.append(book)
    return books


def _month_lines(book, catalog, month, as_of):
    lines = book.rated.get(month)
    if lines is not None:
        return "billed", book.plan_on(dates.month_end(month)), lines
    records = book.usage_by_month.get(month)
    if not records:
        return None
    plan_name = book.plan_on(min(as_of, dates.month_end(month)))
    suspended_days = book.suspended_days if edition.DEPTH >= 7 else ()
    lines = rating.rate_month(catalog, catalog.accounts[book.account_id], plan_name,
                              book.tier, records, suspended_days)
    return "open", plan_name, lines


def rated_usage(books, catalog, as_of):
    depth = edition.DEPTH
    header = ["month", "account_id", "meter", "state", "plan", "units",
              "allowance_units", "billable_units", "charge_cents"]
    if depth >= 7:
        header += ["suspended_units", "suspended_cents"]
    if depth >= 8:
        header += ["tier"]
    current = dates.month_of(as_of)
    rows = []
    for back in range(RATED_MONTHS - 1, -1, -1):
        month = dates.shift_month(current, -back)
        for book in books:
            rated = _month_lines(book, catalog, month, as_of)
            if rated is None:
                continue
            state, plan_name, lines = rated
            tier = book.tier
            if state == "billed":
                tier = [inv.tier for inv in book.invoices if inv.month == month][0]
            for line in lines:
                row = [month, book.account_id, line.meter, state, plan_name, line.units,
                       line.allowance_units, line.billable_units, line.charge_cents]
                if depth >= 7:
                    row += [line.suspended_units, line.suspended_cents]
                if depth >= 8:
                    row += [tier]
                rows.append(row)
    return header, rows


def usage_alerts(books, catalog, as_of):
    header = ["account_id", "meter", "units", "allowance_units", "level"]
    month = dates.month_of(as_of)
    rows = []
    for book in books:
        rated = _month_lines(book, catalog, month, as_of)
        if rated is None:
            continue
        for line in rated[2]:
            level = rating.alert_level(line.units, line.allowance_units)
            if level is not None:
                rows.append([book.account_id, line.meter, line.units,
                             line.allowance_units, level])
    return header, rows


def invoices(books):
    depth = edition.DEPTH
    header = ["month", "account_id", "plan", "issue_date", "due_date", "base_fee_cents",
              "usage_cents", "discount_cents", "minimum_adjustment_cents", "tax_cents",
              "rounding_cents", "total_cents"]
    if depth >= 3:
        header += ["paid_cents", "early_discount_cents", "balance_cents", "settled_date"]
    if depth >= 5:
        header += ["late_fee_cents"]
    if depth >= 7:
        header += ["suspended_usage_cents", "reactivation_fee_cents"]
    if depth >= 8:
        header += ["tier"]
    rows = []
    for book in books:
        for inv in book.invoices:
            row = [inv.month, inv.account_id, inv.plan, dates.iso(inv.issued),
                   dates.iso(inv.due), inv.base_fee, inv.usage, inv.discount,
                   inv.minimum_adjustment, inv.tax, inv.rounding, inv.total]
            if depth >= 3:
                settled = ""
                if inv.settled is not None:
                    settled = dates.iso(inv.settled)
                row += [inv.paid, inv.early_discount, inv.balance, settled]
            if depth >= 5:
                row += [inv.late_fees]
            if depth >= 7:
                row += [inv.suspended_usage, inv.reactivation_fees]
            if depth >= 8:
                row += [inv.tier]
            rows.append(row)
    rows.sort(key=lambda row: (row[0], row[1]))
    return header, rows


def top_accounts(books, as_of):
    depth = edition.DEPTH
    header = ["rank", "account_id", "total_cents"]
    month = invoicing.latest_issued_month(as_of)
    ranked = []
    for book in books:
        if depth >= 4 and dunning.stage(book, as_of) != "none":
            continue
        for inv in book.invoices:
            if inv.month == month:
                ranked.append((-inv.total, book.account_id))
    ranked.sort()
    rows = [[position, account_id, -total]
            for position, (total, account_id) in enumerate(ranked[:TOP_LIMIT], start=1)]
    return header, rows


def payment_allocations(books):
    header = ["event_date", "account_id", "source", "invoice_month", "applied_cents"]
    rows = []
    for book in books:
        for item in book.allocations:
            rows.append((item.day, book.account_id, item.source, item.month, item.amount))
    rows.sort()
    return header, [[dates.iso(row[0])] + list(row[1:]) for row in rows]


def receivables(books, as_of):
    depth = edition.DEPTH
    header = ["account_id", "invoiced_cents", "paid_cents", "early_discount_cents",
              "balance_cents", "credit_cents"]
    if depth >= 4:
        header += ["not_due_cents", "overdue_recent_cents", "overdue_aged_cents",
                   "overdue_old_cents"]
    rows = []
    for book in books:
        if not book.invoices and not book.payments:
            continue
        row = [book.account_id,
               sum(inv.total for inv in book.invoices),
               sum(inv.paid for inv in book.invoices),
               sum(inv.early_discount for inv in book.invoices),
               sum(inv.balance for inv in book.invoices),
               book.credit]
        if depth >= 4:
            row += dunning.ageing(book, as_of)
        rows.append(row)
    return header, rows


def dunning_report(books, as_of):
    header = ["account_id", "overdue_cents", "oldest_due_date", "days_overdue", "stage"]
    rows = []
    for book in books:
        cents, since = ledger.overdue(book, as_of)
        if cents > 0:
            rows.append([book.account_id, cents, dates.iso(since), as_of - since,
                         dunning.stage(book, as_of)])
    return header, rows


def late_fees(books):
    header = ["assessed_date", "account_id", "invoice_month", "days_overdue",
              "open_balance_cents", "fee_cents", "billed_month"]
    rows = []
    for book in books:
        for day, month, days, balance, fee, billed in book.fees:
            rows.append((day, book.account_id, month, days, balance, fee, billed or ""))
    rows.sort()
    return header, [[dates.iso(row[0])] + list(row[1:]) for row in rows]


def account_status(books):
    header = ["account_id", "status", "from_date", "to_date"]
    rows = []
    for book in books:
        for status, first, last in book.intervals:
            until = ""
            if last is not None:
                until = dates.iso(last)
            rows.append([book.account_id, status, dates.iso(first), until])
    return header, rows


def loyalty(books):
    header = ["account_id", "tier", "streak", "invoices", "on_time", "late", "open"]
    rows = []
    for book in books:
        if not book.invoices:
            continue
        on_time = late = pending = 0
        for inv in book.invoices:
            if inv.settled is None:
                pending += 1
            elif inv.settled <= inv.due:
                on_time += 1
            else:
                late += 1
        rows.append([book.account_id, book.tier, book.streak, len(book.invoices),
                     on_time, late, pending])
    return header, rows


def build(feeds, catalog, as_of):
    depth = edition.DEPTH
    books = _books(feeds, catalog, as_of)
    tables = [
        ("daily_usage.csv", ["event_date", "meter", "units", "events", "accounts"],
         [[dates.iso(row[0])] + list(row[1:])
          for row in activity.daily_usage(feeds.usage, as_of)]),
        ("account_activity.csv", ["date", "active", "new", "returning", "lapsed"],
         [[dates.iso(row[0])] + list(row[1:])
          for row in activity.account_activity(feeds.usage, as_of)]),
        ("rated_usage.csv",) + rated_usage(books, catalog, as_of),
        ("usage_alerts.csv",) + usage_alerts(books, catalog, as_of),
        ("invoices.csv",) + invoices(books),
        ("top_accounts.csv",) + top_accounts(books, as_of),
    ]
    if depth >= 3:
        tables.append(("payment_allocations.csv",) + payment_allocations(books))
        tables.append(("receivables.csv",) + receivables(books, as_of))
    if depth >= 4:
        tables.append(("dunning.csv",) + dunning_report(books, as_of))
    if depth >= 5:
        tables.append(("late_fees.csv",) + late_fees(books))
    if depth >= 6:
        tables.append(("account_status.csv",) + account_status(books))
    if depth >= 8:
        tables.append(("loyalty.csv",) + loyalty(books))
    return tables
