"""Reads the delivered feed files and turns them into stock movements."""
import collections
import csv
import os

from stockrep import dates

RECEIPT = 0
SHIPMENT = 1
ADJUSTMENT = 2

FEED_FILES = (
    (RECEIPT, "receipts.csv"),
    (SHIPMENT, "shipments.csv"),
    (ADJUSTMENT, "adjustments.csv"),
)

PAYMENTS_FILE = "payments.csv"

Movement = collections.namedtuple(
    "Movement", "event_date kind id warehouse sku qty unit_cost_cents reason")

Payment = collections.namedtuple("Payment", "id day supplier amount_cents")


def list_deliveries(inbox, as_of):
    names = [name for name in sorted(os.listdir(inbox))
             if dates.is_date(name) and name <= as_of]
    return [name for name in names if os.path.isdir(os.path.join(inbox, name))]


def feed_rows(inbox, deliveries, filename):
    for delivery in deliveries:
        path = os.path.join(inbox, delivery, filename)
        with open(path, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                yield row


def current_records(rows):
    winners = {}
    for row in rows:
        row["version"] = int(row["version"])
        kept = winners.get(row["id"])
        if kept is None or row["version"] > kept["version"]:
            winners[row["id"]] = row
    return [row for row in winners.values() if row["cancelled"] == "0"]


def to_movement(kind, row):
    if kind == RECEIPT:
        return Movement(row["event_date"], kind, row["id"], row["warehouse"], row["sku"],
                        int(row["qty"]), int(row["unit_cost_cents"]), "")
    if kind == SHIPMENT:
        return Movement(row["event_date"], kind, row["id"], row["warehouse"], row["sku"],
                        int(row["qty"]), 0, "")
    return Movement(row["event_date"], kind, row["id"], row["warehouse"], row["sku"],
                    int(row["qty_delta"]), 0, row["reason"])


def posting_key(movement):
    return (movement.event_date, movement.kind, movement.id)


def load_movements(inbox, as_of):
    deliveries = list_deliveries(inbox, as_of)
    movements = []
    for kind, filename in FEED_FILES:
        for row in current_records(feed_rows(inbox, deliveries, filename)):
            movements.append(to_movement(kind, row))
    movements.sort(key=posting_key)
    return movements


def load_payments(inbox, as_of):
    deliveries = list_deliveries(inbox, as_of)
    return [Payment(row["id"], dates.to_ordinal(row["event_date"]), row["supplier"],
                    int(row["amount_cents"]))
            for row in current_records(feed_rows(inbox, deliveries, PAYMENTS_FILE))]
