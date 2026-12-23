"""Reference data: accounts, plans, meter prices and regional tax."""
import collections
import csv
import json
import os

from meterbill import dates

Account = collections.namedtuple("Account", "account_id region signup_plan signup_day")
Plan = collections.namedtuple(
    "Plan", "name base_fee_cents included_units rate_cents_per_1000_units")


class Catalog:
    def __init__(self, meters, plans, accounts, tax_bp):
        self.meters = meters
        self.plans = plans
        self.accounts = accounts
        self.tax_bp = tax_bp


def default_dir(program):
    beside = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(program))), "config")
    if os.path.isdir(beside):
        return beside
    return "/app/config"


def load(config_dir):
    with open(os.path.join(config_dir, "plans.json"), encoding="utf-8") as handle:
        raw = json.load(handle)
    plans = {}
    for name, spec in raw["plans"].items():
        plans[name] = Plan(name, spec["base_fee_cents"], spec["included_units"],
                           spec["rate_cents_per_1000_units"])
    with open(os.path.join(config_dir, "regions.json"), encoding="utf-8") as handle:
        regions = json.load(handle)["regions"]
    tax_bp = {name: spec["tax_bp"] for name, spec in regions.items()}
    accounts = {}
    path = os.path.join(config_dir, "accounts.csv")
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            accounts[row["account_id"]] = Account(
                row["account_id"], row["region"], row["signup_plan"],
                dates.ordinal(row["signup_date"]))
    return Catalog(list(raw["meters"]), plans, accounts, tax_bp)
