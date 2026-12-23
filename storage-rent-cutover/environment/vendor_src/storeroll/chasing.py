"""Ageing of what tenants owe and the collection stage each has reached."""
from storeroll import accounts
from storeroll import edition

AGE_LIMITS = (12, 42)
STAGES = ((11, "final_notice"), (6, "warning"), (2, "reminder"))
FLOOR_CENTS = 900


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
    if edition.DEPTH >= 7 and as_of in account.locked_days:
        return "overlocked"
    cents, since = accounts.overdue(account, as_of)
    if cents < FLOOR_CENTS:
        return "none"
    for days, name in STAGES:
        if as_of - since >= days:
            return name
    return "none"
