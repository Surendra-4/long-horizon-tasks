"""daily_cogs.csv: cost of goods shipped per day and warehouse."""
from stockrep import dates

FILENAME = "daily_cogs.csv"
HEADER = ["date", "warehouse", "units_shipped", "cogs_cents", "shortfall_units"]

DAYS = 14


def build(book, as_of):
    start = dates.add_days(as_of, 1 - DAYS)
    totals = {}
    for line in book.shipment_lines:
        if line.date >= start:
            total = totals.setdefault((line.date, line.warehouse), [0, 0, 0])
            total[0] += line.qty
            total[1] += line.cost_cents
            total[2] += line.shortfall
    return [[date, warehouse] + totals[(date, warehouse)] for date, warehouse in sorted(totals)]


def header():
    return list(HEADER)
