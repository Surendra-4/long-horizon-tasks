"""Lots per warehouse and SKU, and the postings."""
import collections

from stockrep import costing
from stockrep import dates
from stockrep import edition
from stockrep.loader import RECEIPT, SHIPMENT

TAKE_SIDE = {"COUNT": 0, "RETURN": 0, "DAMAGE": 1, "SCRAP": 1}


class Lot(object):
    __slots__ = ("date", "born", "qty", "cost", "landed", "id")

    def __init__(self, date, born, qty, cost, lot_id):
        self.date = date
        self.born = born
        self.qty = qty
        self.cost = cost
        self.landed = cost
        self.id = lot_id


ShipmentLine = collections.namedtuple(
    "ShipmentLine", "date warehouse sku qty shortfall cost_cents")

Received = collections.namedtuple("Received", "day supplier cents")


def lot_order(lot):
    return (lot.born, lot.landed, lot.id)


def take(lots, qty, side):
    """Remove up to `qty` units; returns (units taken, their cost)."""
    taken = 0
    cost_cents = 0
    for lot in (lots[::-1] if side else lots):
        if taken == qty:
            break
        units = min(lot.qty, qty - taken)
        lot.qty -= units
        taken += units
        cost_cents += units * lot.cost
    lots[:] = [lot for lot in lots if lot.qty > 0]
    return taken, cost_cents


class Item(object):
    """One SKU in one warehouse."""

    def __init__(self, warehouse, sku):
        self.warehouse = warehouse
        self.sku = sku
        self.lots = []

    def add(self, lot):
        self.lots.append(lot)
        self.lots.sort(key=lot_order)

    def on_hand(self):
        return sum(lot.qty for lot in self.lots)

    def value_cents(self):
        return sum(lot.qty * lot.cost for lot in self.lots)


class Book(object):

    def __init__(self, ref):
        self.ref = ref
        self.items = {}
        self.shipment_lines = []
        self.received = []
        self.accounts = []

    def item(self, warehouse, sku):
        key = (warehouse, sku)
        if key not in self.items:
            self.items[key] = Item(warehouse, sku)
        return self.items[key]

    def stocked(self):
        found = []
        for key in sorted(self.items):
            quantity = self.items[key].on_hand()
            if quantity > 0:
                found.append((self.items[key], quantity))
        return found

    def post_receipt(self, movement, today):
        item = self.item(movement.warehouse, movement.sku)
        sku = self.ref.skus[movement.sku]
        cost = costing.receipt_unit_cost(
            movement.unit_cost_cents, movement.qty, sku.standard_cost,
            self.ref.zones[movement.warehouse])
        item.add(Lot(movement.event_date, today, movement.qty, cost, movement.id))
        self.received.append(Received(today, sku.supplier, movement.qty * cost))

    def post_shipment(self, movement):
        item = self.item(movement.warehouse, movement.sku)
        taken, cost = take(item.lots, movement.qty, 0)
        shortfall = movement.qty - taken
        cost += costing.shortfall_cost(shortfall, self.ref.skus[movement.sku].standard_cost)
        self.shipment_lines.append(ShipmentLine(
            movement.event_date, movement.warehouse, movement.sku, movement.qty, shortfall, cost))

    def post_adjustment(self, movement, today):
        item = self.item(movement.warehouse, movement.sku)
        if movement.qty > 0:
            cost = costing.adjustment_unit_cost(
                movement.reason, self.ref.skus[movement.sku].standard_cost)
            item.add(Lot(movement.event_date, today, movement.qty, cost, movement.id))
        else:
            take(item.lots, -movement.qty, TAKE_SIDE[movement.reason])

    def post(self, movement, today):
        if movement.kind == RECEIPT:
            self.post_receipt(movement, today)
        elif edition.DEPTH >= 2:
            if movement.kind == SHIPMENT:
                self.post_shipment(movement)
            else:
                self.post_adjustment(movement, today)


def run(movements, ref, as_of):
    book = Book(ref)
    by_day = {}
    for movement in movements:
        by_day.setdefault(movement.event_date, []).append(movement)
    for day in dates.day_range(min(by_day, default=as_of), as_of):
        today = dates.to_ordinal(day)
        for movement in by_day.get(day, ()):
            book.post(movement, today)
    return book
