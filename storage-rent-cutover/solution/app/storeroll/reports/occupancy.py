"""occupancy.csv: units let per size class over the last two weeks."""
from storeroll import dates
from storeroll import leases

FILENAME = "occupancy.csv"
DAYS = 14


def header():
    return ["date", "size_class", "units", "occupied", "free", "occupancy_bp"]


def build(state):
    rows = []
    for day in range(state.as_of - DAYS + 1, state.as_of + 1):
        for name, total, used, free, share in leases.occupancy(state.leases, state.facility, day):
            rows.append([dates.iso(day), name, total, used, free, share])
    return rows
