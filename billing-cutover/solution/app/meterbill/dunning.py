"""Ageing of what is owed and the collection stage of each account."""
from meterbill import edition
from meterbill import ledger

AGEING_LIMITS = (15, 45)
DUNNING_STAGES = ((20, "final_notice"), (10, "warning"), (3, "reminder"))
DUNNING_CENTS = 500


def ageing(book, as_of):
    columns = [0] * (len(AGEING_LIMITS) + 2)
    for invoice in book.open:
        days = as_of - invoice.due
        column = 0
        if days > 0:
            column = 1
            for limit in AGEING_LIMITS:
                if days > limit:
                    column += 1
        columns[column] += invoice.balance
    return columns


def stage(book, as_of):
    if edition.DEPTH >= 6 and as_of in book.suspended_days:
        return "suspended"
    cents, since = ledger.overdue(book, as_of)
    if cents < DUNNING_CENTS:
        return "none"
    for days, name in DUNNING_STAGES:
        if as_of - since >= days:
            return name
    return "none"
