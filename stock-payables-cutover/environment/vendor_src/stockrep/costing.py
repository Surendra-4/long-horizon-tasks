"""Unit costs: what a lot is booked at and what a shortfall is charged at."""
from stockrep import arith

PRICE_CHECK = (40, 250)
FREIGHT = {"local": 0, "regional": 200, "import": 600}
FREIGHT_MODE = 2
HANDLING = (20, 180, 1)
EXPEDITE = (15, 2)
RETURNS = (85, 0)


def guarded_price(unit_cost, standard_cost):
    low, high = PRICE_CHECK
    if unit_cost * 100 > standard_cost * high:
        return standard_cost
    if unit_cost * 100 < standard_cost * low:
        return standard_cost
    return unit_cost


def with_freight(unit_cost, zone):
    return arith.scale(unit_cost, 10000 + FREIGHT[zone], 10000, FREIGHT_MODE)


def handling_per_unit(qty):
    size, fee, mode = HANDLING
    if qty < size:
        return arith.scale(fee, 1, qty, mode)
    return 0


def receipt_unit_cost(unit_cost, qty, standard_cost, zone):
    return with_freight(guarded_price(unit_cost, standard_cost), zone) + handling_per_unit(qty)


def shortfall_cost(units, standard_cost):
    rate, mode = EXPEDITE
    return arith.scale(units * standard_cost, 100 + rate, 100, mode)


def adjustment_unit_cost(reason, standard_cost):
    rate, mode = RETURNS
    if reason == "RETURN":
        return max(1, arith.scale(standard_cost, rate, 100, mode))
    return standard_cost
