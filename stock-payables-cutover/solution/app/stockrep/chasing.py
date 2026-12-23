"""Ageing of what is owed and the reminder stage each supplier has reached."""
from stockrep import accounts
from stockrep import edition

AGE_LIMITS = (20, 50)
STAGES = ((16, "final_notice"), (9, "warning"), (4, "reminder"))
FLOOR_CENTS = 3500


def ageing(account, as_of):
    columns = [0] * (len(AGE_LIMITS) + 2)
    for statement in account.open:
        days = as_of - statement.due
        column = 0
        if days > 0:
            column = 1
            for limit in AGE_LIMITS:
                if days > limit:
                    column += 1
        columns[column] += statement.balance
    return columns


def stage(account, as_of):
    if edition.DEPTH >= 7 and as_of in account.on_stop_days:
        return "on_stop"
    cents, since = accounts.overdue(account, as_of)
    if cents < FLOOR_CENTS:
        return "none"
    for days, name in STAGES:
        if as_of - since >= days:
            return name
    return "none"
