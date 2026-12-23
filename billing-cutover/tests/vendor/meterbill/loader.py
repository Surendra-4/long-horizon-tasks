"""Reads the delivered feed files and resolves them to current records."""
import collections
import csv
import os

from meterbill import dates

USAGE_FILE = "usage.csv"
PLAN_CHANGES_FILE = "plan_changes.csv"
PAYMENTS_FILE = "payments.csv"

Usage = collections.namedtuple("Usage", "id day account_id meter units")
PlanChange = collections.namedtuple("PlanChange", "id day account_id plan")
Payment = collections.namedtuple("Payment", "id day account_id amount_cents")

Feeds = collections.namedtuple("Feeds", "usage plan_changes payments")


def delivery_dates(inbox, as_of):
    found = []
    for name in os.listdir(inbox):
        if not dates.is_date(name) or name > as_of:
            continue
        if os.path.isdir(os.path.join(inbox, name)):
            found.append(name)
    return sorted(found)


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def merge(latest, rows):
    for row in rows:
        version = int(row["version"])
        known = latest.get(row["id"])
        if known is None or version > known[0]:
            latest[row["id"]] = (version, row)


def current(latest):
    return [row for _, row in latest.values() if row["cancelled"] != "1"]


def build(usage_rows, change_rows, payment_rows):
    usage = [
        Usage(row["id"], dates.ordinal(row["event_date"]), row["account_id"],
              row["meter"], int(row["units"]))
        for row in usage_rows
    ]
    plan_changes = [
        PlanChange(row["id"], dates.ordinal(row["event_date"]), row["account_id"],
                   row["plan"])
        for row in change_rows
    ]
    payments = [
        Payment(row["id"], dates.ordinal(row["event_date"]), row["account_id"],
                int(row["amount_cents"]))
        for row in payment_rows
    ]
    return Feeds(usage, plan_changes, payments)


def load(inbox, as_of):
    latest = {USAGE_FILE: {}, PLAN_CHANGES_FILE: {}, PAYMENTS_FILE: {}}
    for day in delivery_dates(inbox, as_of):
        for filename, records in latest.items():
            merge(records, read_rows(os.path.join(inbox, day, filename)))
    return build(current(latest[USAGE_FILE]), current(latest[PLAN_CHANGES_FILE]),
                 current(latest[PAYMENTS_FILE]))
