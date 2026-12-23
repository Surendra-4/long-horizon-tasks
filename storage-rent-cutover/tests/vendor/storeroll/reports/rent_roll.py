"""rent_roll.csv: what every lease is charged per month."""
from storeroll import dates
from storeroll import leases

FILENAME = "rent_roll.csv"
MONTHS = 3


def header():
    return ["month", "tenant", "unit", "days", "rent_cents", "discount_cents",
            "minimum_adjustment_cents", "protection_cents", "admin_fee_cents", "total_cents"]


def build(state):
    current = dates.month_of(state.as_of)
    rows = []
    for back in range(MONTHS - 1, -1, -1):
        month = dates.shift_month(current, -back)
        for item in leases.month_lines(state.leases, month, state.as_of):
            rows.append(list(item))
    return rows
