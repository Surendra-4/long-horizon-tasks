"""Reference data: warehouses, SKUs and the suppliers they are bought from."""
import collections
import csv
import os

Sku = collections.namedtuple(
    "Sku", "sku standard_cost pack_size min_order_qty lead_time_days shelf_life_days supplier")

ReferenceData = collections.namedtuple("ReferenceData", "warehouses zones skus suppliers")


def _read(config_dir, filename):
    with open(os.path.join(config_dir, filename), newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load(config_dir):
    zones = {}
    for row in _read(config_dir, "warehouses.csv"):
        zones[row["warehouse"]] = row["freight_zone"]
    skus = {}
    for row in _read(config_dir, "skus.csv"):
        skus[row["sku"]] = Sku(
            row["sku"], int(row["standard_cost_cents"]), int(row["pack_size"]),
            int(row["min_order_qty"]), int(row["lead_time_days"]), int(row["shelf_life_days"]),
            row["supplier"])
    suppliers = sorted(set(sku.supplier for sku in skus.values()))
    return ReferenceData(sorted(zones), zones, skus, suppliers)
