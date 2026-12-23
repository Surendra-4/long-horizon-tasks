"""Reads the delivered feed files and resolves them to current records."""
import collections
import csv
import os

from storeroll import dates

RENTALS_FILE = "rentals.csv"
PAYMENTS_FILE = "payments.csv"

Rental = collections.namedtuple("Rental", "id day tenant unit kind rent_cents")
Payment = collections.namedtuple("Payment", "id day tenant amount_cents")
Feeds = collections.namedtuple("Feeds", "rentals payments")


def delivery_dates(inbox, as_of):
    found = []
    for name in os.listdir(inbox):
        if dates.is_date(name) and name <= as_of and os.path.isdir(os.path.join(inbox, name)):
            found.append(name)
    return sorted(found)


def current(inbox, deliveries, filename):
    latest = {}
    for day in deliveries:
        with open(os.path.join(inbox, day, filename), newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                version = int(row["version"])
                known = latest.get(row["id"])
                if known is None or version > known[0]:
                    latest[row["id"]] = (version, row)
    return [row for _, row in latest.values() if row["cancelled"] != "1"]


def load(inbox, as_of):
    deliveries = delivery_dates(inbox, as_of)
    rentals = [Rental(row["id"], dates.ordinal(row["event_date"]), row["tenant"], row["unit"],
                      row["kind"], int(row["rent_cents"]))
               for row in current(inbox, deliveries, RENTALS_FILE)]
    payments = [Payment(row["id"], dates.ordinal(row["event_date"]), row["tenant"],
                        int(row["amount_cents"]))
                for row in current(inbox, deliveries, PAYMENTS_FILE)]
    return Feeds(rentals, payments)
