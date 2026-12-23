"""Reference data: storage units and tenants."""
import collections
import csv
import os

Unit = collections.namedtuple("Unit", "unit size_class floor list_rent_cents")
Facility = collections.namedtuple("Facility", "units size_classes tenants")


def _read(config_dir, filename):
    with open(os.path.join(config_dir, filename), newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load(config_dir):
    units = {}
    for row in _read(config_dir, "units.csv"):
        units[row["unit"]] = Unit(row["unit"], row["size_class"], int(row["floor"]),
                                  int(row["list_rent_cents"]))
    tenants = sorted(row["tenant"] for row in _read(config_dir, "tenants.csv"))
    classes = sorted(set(unit.size_class for unit in units.values()))
    return Facility(units, classes, tenants)
