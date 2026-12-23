"""reminders.csv: suppliers with an overdue balance and how far they have gone."""
from stockrep import accounts
from stockrep import chasing
from stockrep import dates

FILENAME = "reminders.csv"


def header():
    return ["supplier", "overdue_cents", "oldest_due_date", "days_overdue", "stage"]


def build(book, as_of):
    day = dates.to_ordinal(as_of)
    rows = []
    for account in book.accounts:
        cents, since = accounts.overdue(account, day)
        if cents > 0:
            rows.append([account.supplier, cents, dates.from_ordinal(since), day - since,
                         chasing.stage(account, day)])
    return rows
