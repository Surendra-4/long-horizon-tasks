"""Billing (vendor edition): what the generator engine needs to produce feeds.

Ordinary accounts use the service at random and pay according to a fixed payer
habit. Every fifth account is a probe: silent unless the profile sets `probe`,
and then it runs a scripted boundary scenario whose rows are pinned.

Payment decisions are closed-loop. The engine reports the final content of
every record through observe(); on a decision day the account's ledger is
rebuilt with the batch program's own code and exact amounts are paid. The
program package is imported from `vendor/` next to this file (or from the
directory named by METERBILL_DIR).
"""
import datetime
import json
import os
import sys
import types

FILES = ["usage.csv", "plan_changes.csv", "payments.csv"]

HEADERS = {
    "usage.csv": ["id", "version", "event_date", "cancelled", "account_id", "meter", "units"],
    "plan_changes.csv": ["id", "version", "event_date", "cancelled", "account_id", "plan"],
    "payments.csv": ["id", "version", "event_date", "cancelled", "account_id", "amount_cents"],
}

MOVE_COLUMNS = {
    "usage.csv": ["account_id", "meter"],
    "plan_changes.csv": ["account_id"],
    "payments.csv": ["account_id"],
}

EXTRA_KNOBS = {"probe": 0, "extra": 0}

_MILD = {"late": [880, 90, 20, 10], "dup": 15, "revise": 40, "max_versions": 3,
         "stale": 150, "drop_version": 100, "cancel": 20, "uncancel": 200,
         "quiet_file": 20, "repeat": 0, "scale": 1000, "edge": 0}

PROFILES = {
    "ordinary": dict(_MILD, probe=0),
    "edges": dict(_MILD, probe=1, extra=1),
    "edges_noisy": {"late": [450, 200, 150, 200], "dup": 120, "revise": 250, "max_versions": 5,
                    "stale": 350, "drop_version": 250, "cancel": 150, "uncancel": 350,
                    "quiet_file": 100, "repeat": 0, "scale": 1000, "edge": 1, "probe": 1,
                    "extra": 1},
}

FULL_SCALE = 1000
USAGE_PER_1000 = 600           # usage rows per date at scale 1000
PLAN_CHANGES_PER_1000 = 3      # per date at scale 1000
SAME_DAY_CHANGE_PERCENT = 25
UNIT_MAX = {"api": 3000, "storage": 1000, "egress": 2000}

SPARSE_ACCOUNT_PERCENT = 40
SPARSE_ROW_PERCENT = 8
WHALE_ACCOUNT_PERCENT = 8      # share of the busier accounts that are very large
WHALE_ROW_PERCENT = 12         # share of usage rows that go to them on top
PROBE_EVERY = 5                # accounts at index % 5 == 4 are probes
EXTRA_ACCOUNTS = 12            # ordinary accounts that follow a script when the profile sets `extra`
EXTRA_KINDS = ["departed", "departed", "standing"]
BIG_API_UNITS = 2000000        # monthly api usage of an account that ranks among the largest

# Ordinary accounts only ever pay on these days of the month. With invoices
# issued on the 4th and due on the 16th (22nd for the longest terms) none of
# them is an invoice-run day, an early-payment edge, a due date, a fee day or
# a suspension day, so the sample shows the behaviour without its edges.
SAFE_DAYS_OF_MONTH = [6, 7, 11, 12, 13, 20, 28]
PROMPT_OFFSETS = [2, 3, 7, 8, 9]           # days after the invoice run
PARTIAL_FIRST = [2, 3, 7, 8, 9, 16]
SLOPPY_ONE_IN = 4                          # chance per safe day

_MASK = (1 << 64) - 1
_V = None
LAST_WORLD = None


def _mix(z):
    z &= _MASK
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK
    return z ^ (z >> 31)


def _vendor():
    """The batch program's modules and the constants the scenarios aim at."""
    global _V
    if _V is None:
        root = os.environ.get("METERBILL_DIR") or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "vendor")
        if root not in sys.path:
            sys.path.insert(0, root)
        keep = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            from meterbill import activity, arith, catalog, dates, dunning, edition
            from meterbill import invoicing, ledger, loader, rating
        finally:
            sys.dont_write_bytecode = keep
        _V = types.SimpleNamespace(
            activity=activity, arith=arith, catalog=catalog, dates=dates, dunning=dunning,
            edition=edition, invoicing=invoicing, ledger=ledger, loader=loader,
            rating=rating)
    return _V


# ---- calendar ---------------------------------------------------------------

def _month_len(year, month):
    following = datetime.date(year + (month == 12), month % 12 + 1, 1)
    return (following - datetime.date(year, month, 1)).days


def _calendar(day):
    d = datetime.date.fromordinal(day)
    return types.SimpleNamespace(
        year=d.year, month=d.month, dom=d.day, first=day - d.day + 1,
        length=_month_len(d.year, d.month), index=d.year * 12 + d.month)


def _is_issue_day(day):
    lag = _vendor().invoicing.ISSUE_LAG_DAYS
    return datetime.date.fromordinal(day - lag + 1).day == 1


def _next_issue_day(day):
    """First invoice-run day on or after `day`."""
    while not _is_issue_day(day):
        day += 1
    return day


# ---- world ------------------------------------------------------------------

def load_world(config_dir):
    v = _vendor()
    rows = []
    with open(os.path.join(config_dir, "accounts.csv"), encoding="utf-8", newline="") as f:
        lines = f.read().split("\n")
    names = lines[0].split(",")
    for line in lines[1:]:
        if line:
            rows.append(dict(zip(names, line.split(","))))
    with open(os.path.join(config_dir, "plans.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    n = len(rows)
    probes = [i for i in range(n) if i % PROBE_EVERY == PROBE_EVERY - 1]
    is_probe = [i % PROBE_EVERY == PROBE_EVERY - 1 for i in range(n)]
    ordinary = [i for i in range(n) if not is_probe[i]]
    order = sorted(ordinary, key=lambda i: (_mix(2 * i + 1), i))
    period, duty, phase, sparse, weight, payer, flags = [], [], [], [], [], [], []
    for i in range(n):
        h = _mix(0xA5A5A5 + 7919 * i)
        p = 35 + h % 56
        d = (p * (40 + (h >> 16) % 61) + 99) // 100
        if 18 <= p - d <= 23:          # keep idle stretches away from the lapse edge
            d = p - 16
        period.append(p)
        duty.append(d)
        phase.append((h >> 32) % p)
        g = _mix(0x5EED5EED + 104729 * i)
        is_sparse = g % 100 < SPARSE_ACCOUNT_PERCENT
        t = _mix(0xBEEF + 7717 * i)
        kind = t % 100
        habit = ("prompt" if kind < 40 else "late" if kind < 60 else "partial" if kind < 75
                 else "nonpayer" if kind < 85 else "sloppy")
        if habit == "nonpayer":
            is_sparse = False
        sparse.append(is_sparse)
        weight.append(1 if (not is_sparse and (g >> 8) % 100 < WHALE_ACCOUNT_PERCENT) else 0)
        payer.append(habit)
        flags.append(t >> 8)
    return {
        "accounts": [row["account_id"] for row in rows],
        "rows": rows,
        "plans": list(cfg["plans"]),
        "plan_specs": cfg["plans"],
        "meters": list(cfg["meters"]),
        "catalog": v.catalog.load(config_dir),
        "probes": probes, "is_probe": is_probe, "ordinary": ordinary, "order": order,
        "period": period, "duty": duty, "phase": phase, "sparse": sparse,
        "weight": weight, "payer": payer, "flags": flags,
        "scale": FULL_SCALE, "active": [], "eligible": {},
        "probe": 0, "extras": [], "seed": 0, "start": None, "days": 0,
        "truth": {name: {} for name in FILES},
        "agenda": {}, "memo": {}, "paid_months": {}, "stats": {},
    }


def configure(world, knobs, seed, start_date, days):
    global LAST_WORLD
    LAST_WORLD = world          # authoring aid: scenario statistics of the latest run
    world["probe"] = int(knobs.get("probe", 0))
    world["extras"] = world["order"][-EXTRA_ACCOUNTS:] if int(knobs.get("extra", 0)) else []
    world["eligible"] = {}
    world["seed"] = int(seed)
    world["start"] = datetime.date.fromisoformat(start_date).toordinal()
    world["days"] = int(days)
    world["start_index"] = _calendar(world["start"]).index


def observe(world, file, event_date, payload):
    """Final content of one record, as the batch program will see it."""
    if payload is None:
        return
    v = _vendor()
    day = v.dates.ordinal(event_date)
    account = payload["account_id"]
    rid = payload.get("_id", "")
    if file == "usage.csv":
        record = v.loader.Usage(rid, day, account, payload["meter"], int(payload["units"]))
    elif file == "plan_changes.csv":
        record = v.loader.PlanChange(rid, day, account, payload["plan"])
    else:
        record = v.loader.Payment(rid, day, account, int(payload["amount_cents"]))
    world["truth"][file].setdefault(account, []).append(record)


def _eligible(world, scale):
    found = world["eligible"].get(scale)
    if found is None:
        n = len(world["ordinary"])
        count = -(-n * min(scale, FULL_SCALE) // FULL_SCALE)
        found = [i for i in world["order"][:max(1, count)] if i not in world["extras"]]
        world["eligible"][scale] = found
    return found


def _month_index(world, day):
    return _calendar(day).index - world["start_index"]


def _active(world, i, day):
    if world["payer"][i] == "nonpayer":
        # always in use, except that some sit out one month in four
        return not (world["flags"][i] % 2 == 0 and _month_index(world, day) % 4 == 2)
    return (day + world["phase"][i]) % world["period"][i] < world["duty"][i]


# ---- ledger access ----------------------------------------------------------

def _book(world, i, day, extra_usage=()):
    v = _vendor()
    account = world["accounts"][i]
    truth = world["truth"]
    usage = truth["usage.csv"].get(account, [])
    if extra_usage:
        usage = usage + list(extra_usage)
    return v.ledger.simulate(world["catalog"], account, usage,
                             truth["plan_changes.csv"].get(account, []),
                             truth["payments.csv"].get(account, []), day)


def _open(world, i, book):
    if _vendor().edition.DEPTH < 3:
        done = world["paid_months"].get(i, ())
        return [invoice for invoice in book.invoices if invoice.month not in done]
    return [invoice for invoice in book.invoices if invoice.settled is None]


def _mark_paid(world, i, book):
    if _vendor().edition.DEPTH < 3:
        world["paid_months"].setdefault(i, set()).update(inv.month for inv in book.invoices)


def _to_settle(world, i, book, day):
    v = _vendor()
    return sum(v.ledger.amount_to_settle(invoice, day) for invoice in _open(world, i, book))


def _owed(world, i, book):
    return sum(invoice.total - invoice.paid for invoice in _open(world, i, book))


def _overdue(world, i, book, day):
    return sum(invoice.total - invoice.paid for invoice in _open(world, i, book)
               if day > invoice.due)


def _clear_of_edges(remainder, rng):
    """Move a remainder that sits close to a collection threshold away from it."""
    v = _vendor()
    for edge in (v.dunning.DUNNING_CENTS, v.ledger.REACTIVATION_CENTS,
                 v.ledger.SUSPENSION_CENTS):
        if edge - 300 <= remainder <= edge + 300:
            remainder = edge + 301 + rng.below(400)
    return remainder


def _schedule(world, day, i, kind, arg=None):
    world["agenda"].setdefault(day, []).append((i, kind, arg))


def _count(world, name):
    world["stats"][name] = world["stats"].get(name, 0) + 1


def _run_agenda(world, rng, day, payments):
    for i, kind, arg in world["agenda"].pop(day, ()):
        book = _book(world, i, day)
        amounts = []
        if kind == "settle":
            amounts = [_to_settle(world, i, book, day)]
        elif kind == "settle_minus":
            amounts = [_to_settle(world, i, book, day) - arg]
        elif kind == "settle_plus_share":      # settle and leave arg tenths of the newest total as credit
            due = _to_settle(world, i, book, day)
            if due > 0 and book.invoices:
                amounts = [due + book.invoices[-1].total * arg // 10]
        elif kind == "owed_minus":
            amounts = [_owed(world, i, book) - arg]
        elif kind == "overdue_minus":
            amounts = [_overdue(world, i, book, day) - arg]
        elif kind == "split":
            due = _to_settle(world, i, book, day)
            first = due * arg // 100
            amounts = [first, due - first]
        elif kind == "part":
            owed = _owed(world, i, book)
            if owed > 0:
                if arg >= 86:              # now and then all but a trifle
                    remainder = 20 + rng.below(131)
                else:
                    remainder = _clear_of_edges(owed - owed * arg // 100, rng)
                amounts = [owed - remainder if remainder < owed else _to_settle(world, i, book, day)]
        elif kind == "sloppy":
            owed = _owed(world, i, book)
            if owed > 0:
                pay = max(1, owed * (30 + rng.below(141)) // 100)
                if pay < owed:
                    pay = owed - _clear_of_edges(owed - pay, rng)
                amounts = [pay]
            elif rng.below(2) == 0:
                amounts = [500 + rng.below(19501)]
        paid = False
        for amount in amounts:
            if amount > 0:
                row = {"account_id": world["accounts"][i], "amount_cents": amount}
                if world["is_probe"][i] or i in world["extras"]:
                    row["_pin"] = 1
                payments.append(row)
                paid = True
                _count(world, "payments_" + kind)
        if paid:
            _mark_paid(world, i, book)


# ---- ordinary accounts -------------------------------------------------------

def _ordinary_usage(world, rng, day, scale, usage):
    accounts = world["accounts"]
    meters = world["meters"]
    dense, sparse, whales, active = [], [], [], []
    for i in _eligible(world, scale):
        if _active(world, i, day):
            active.append(accounts[i])
            if world["sparse"][i]:
                sparse.append(i)
            else:
                dense.append(i)
                if world["weight"][i]:
                    whales.append(i)
    world["active"] = active
    if not dense and not sparse:
        return
    if not dense:
        dense = sparse
    if not sparse:
        sparse = dense
    if not whales:
        whales = dense
    unit_max = [UNIT_MAX[m] for m in meters]
    for _ in range(USAGE_PER_1000 * scale * (900 + rng.below(201)) // 1000000):
        x = rng.next()
        x, tier = divmod(x, 100)
        pool = (sparse if tier < SPARSE_ROW_PERCENT
                else whales if tier < SPARSE_ROW_PERCENT + WHALE_ROW_PERCENT else dense)
        x, a = divmod(x, len(pool))
        x, m = divmod(x, len(meters))
        usage.append({"account_id": accounts[pool[a]], "meter": meters[m],
                      "units": 1 + x % unit_max[m]})


def _ordinary_plan_changes(world, rng, day, scale, changes):
    accounts = world["accounts"]
    plans = world["plans"]
    eligible = _eligible(world, scale)
    per_million = PLAN_CHANGES_PER_1000 * scale * (700 + rng.below(601))
    wanted = per_million // 1000000 + (1 if rng.below(1000000) < per_million % 1000000 else 0)
    made = 0
    while made < wanted:
        x = rng.next()
        x, a = divmod(x, len(eligible))
        x, p = divmod(x, len(plans))
        changes.append({"account_id": accounts[eligible[a]], "plan": plans[p]})
        made += 1
        if x % 100 < SAME_DAY_CHANGE_PERCENT:
            changes.append({"account_id": accounts[eligible[a]],
                            "plan": plans[(p + 1 + (x // 100) % (len(plans) - 1)) % len(plans)]})
            made += 1


def _safe_day(day):
    """First day on or after `day` on which ordinary accounts pay."""
    while datetime.date.fromordinal(day).day not in SAFE_DAYS_OF_MONTH:
        day += 1
    return day


def _ordinary_payers(world, rng, day, scale):
    """On an invoice-run day every ordinary account plans how it will pay."""
    for i in _eligible(world, scale):
        habit = world["payer"][i]
        x = rng.next()
        memo = world["memo"].setdefault(i, {})
        if habit == "nonpayer":
            if "first_run" not in memo:
                if not world["truth"]["usage.csv"].get(world["accounts"][i]):
                    continue
                memo["first_run"] = day
                if (world["flags"][i] >> 1) % 2 == 0:
                    memo["comeback"] = _safe_day(day + 55 + x % 21)
                    _schedule(world, memo["comeback"], i, "settle")
                continue
            if "comeback" not in memo or day <= memo["comeback"]:
                continue
            habit = "prompt"
        if habit == "prompt":
            _schedule(world, day + PROMPT_OFFSETS[x % len(PROMPT_OFFSETS)], i, "settle")
        elif habit == "late":
            # the 20th, the 28th, or early the following month
            when = [day + 16, day + 24, _safe_day(day + 30), _safe_day(day + 30) + 1][x % 4]
            _schedule(world, when, i, "settle")
        elif habit == "partial":
            x, a = divmod(x, len(PARTIAL_FIRST))
            x, share = divmod(x, 51)
            _schedule(world, day + PARTIAL_FIRST[a], i, "part", 40 + share)
            if x % 4:
                later = day + 24 if PARTIAL_FIRST[a] < 16 else _safe_day(day + 34)
                _schedule(world, later, i, "settle")


def _sloppy_payers(world, rng, day, scale):
    if datetime.date.fromordinal(day).day not in SAFE_DAYS_OF_MONTH:
        return
    for i in _eligible(world, scale):
        if world["payer"][i] == "sloppy" and rng.below(SLOPPY_ONE_IN) == 0:
            _schedule(world, day, i, "sloppy")


# ---- probe scenarios ---------------------------------------------------------
# Each scenario is a function called once per probe account and day.

def _allowance(world, i, meter):
    v = _vendor()
    cat = world["catalog"]
    account = cat.accounts[world["accounts"][i]]
    return v.rating.allowance(account, cat.plans[account.signup_plan], meter)


def _pin(world, i, **fields):
    row = {"account_id": world["accounts"][i], "_pin": 1}
    row.update(fields)
    return row


def _monthly_api(world, i, cal, out, extra, dom=3):
    """One api row a month that goes `extra` units over the allowance."""
    if cal.dom == dom or (world["today"] == world["start"] and cal.dom > dom):
        out[0].append(_pin(world, i, meter="api", units=_allowance(world, i, "api") + extra))


def _prompt(world, i, day, offset=1):
    if _is_issue_day(day):
        _schedule(world, day + offset, i, "settle")


def _new_invoice(world, i, day):
    """The invoice issued today for this account, if there is one."""
    if not _is_issue_day(day):
        return None
    book = _book(world, i, day)
    if book.invoices and book.invoices[-1].issued == day:
        return book.invoices[-1]
    return None


def _unit_targets():
    v = _vendor()
    targets = []
    for meter in ("api", "storage", "egress"):
        for delta in (-1, 0, 1):
            targets.append((meter, "allow", delta))
    for delta in (-1, 0, 1):
        targets.append(("egress", "block", delta))
    for which in (0, 1):
        for delta in (-1, 0, 1):
            targets.append(("api", "tier%d" % which, delta))
    meters = ("api", "storage", "egress")
    for n, (share_bp, _) in enumerate(v.rating.ALERT_LEVELS):
        for delta in (-1, 0):
            targets.append((meters[(n + delta) % 3], "alert", (share_bp, delta)))
    return targets


def _unit_plan(world, i, j, cal):
    """dom -> rows for a month in which one meter lands exactly on a boundary."""
    v = _vendor()
    targets = _unit_targets()
    pick = (j + cal.index + world["seed"]) % len(targets)
    meter, kind, arg = targets[pick]
    allowed = _allowance(world, i, meter)
    spread_late = pick % 2 == 1
    if kind == "allow":
        total = allowed + arg
    elif kind == "block":
        total = allowed + (1 + (j + cal.index) % 6) * v.rating.EGRESS_BLOCK_UNITS + arg
    elif kind.startswith("tier"):
        total = allowed + v.rating.API_TIERS[int(kind[4:])][0] + arg
    else:
        share_bp, delta = arg
        total = -(-allowed * share_bp // 10000) + delta
        spread_late = False
    plan = {}
    if meter != "api":
        plan.setdefault(3, []).append(("api", 100))
    if total < 6:
        if total > 0:
            plan.setdefault(3, []).append((meter, total))
        return plan
    parts = [total // 3, total // 3, total - 2 * (total // 3)]
    days = [3, 8, cal.length if spread_late else 12]
    for dom, part in zip(days, parts):
        rows = plan.setdefault(dom, [])
        rows.append((meter, part))
        if meter == "storage":         # lower readings the same day must not count
            rows.append((meter, max(1, part - 1)))
            rows.append((meter, max(1, part // 2)))
    return plan


def _scenario_units(world, rng, day, cal, i, j, out):
    memo = world["memo"].setdefault(i, {})
    if memo.get("month") != cal.index:
        memo["month"] = cal.index
        if cal.dom <= 3:
            memo["plan"] = _unit_plan(world, i, j, cal)
        else:
            memo["plan"] = {cal.dom: [("api", 100)]}
    for meter, units in memo["plan"].get(cal.dom, ()):
        out[0].append(_pin(world, i, meter=meter, units=units))
    _prompt(world, i, day)


def _scenario_plan(world, rng, day, cal, i, j, out):
    plans = world["plans"]
    memo = world["memo"].setdefault(i, {})
    if "plan" not in memo:
        memo["plan"] = plans.index(world["rows"][i]["signup_plan"])
    pick = (j + cal.index + world["seed"]) % 6
    change_dom = [1, cal.length, 15, 2, cal.length - 1, 16][pick]
    if cal.dom == change_dom:
        memo["plan"] = (memo["plan"] + 1 + (j + cal.index) % 3) % len(plans)
        out[1].append(_pin(world, i, plan=plans[memo["plan"]]))
        if cal.index % 3 == 0:          # a second change the same day
            memo["plan"] = (memo["plan"] + 1) % len(plans)
            out[1].append(_pin(world, i, plan=plans[memo["plan"]]))
    if cal.dom == 3 or (day == world["start"] and cal.dom > 3):
        out[0].append(_pin(world, i, meter="api", units=2000))
    if cal.dom == 5:
        out[0].append(_pin(world, i, meter="storage", units=40))
        out[0].append(_pin(world, i, meter="storage", units=25))
    _prompt(world, i, day)


def _scenario_lapse(world, rng, day, cal, i, j, out):
    v = _vendor()
    memo = world["memo"].setdefault(i, {})
    if "next" not in memo:
        memo["next"] = world["start"] + j % 5
        memo["step"] = (j + world["seed"]) % 3
    if day == memo["next"]:
        out[0].append(_pin(world, i, meter="api", units=60))
        gaps = [v.activity.LAPSE_DAYS - 1, v.activity.LAPSE_DAYS, v.activity.LAPSE_DAYS + 1]
        memo["next"] = day + gaps[memo["step"] % 3]
        memo["step"] += 1
    _prompt(world, i, day)


def _cent_targets():
    v = _vendor()
    targets = []
    for n in range(len(v.invoicing.VOLUME_DISCOUNTS)):
        for delta in (-1, 0):
            targets.append(("discount", n, delta))
    for delta in (-1, 0, 1):
        targets.append(("minimum", delta, 0))
    for parity in (0, 1):
        targets.append(("taxhalf", parity, 0))
    for rest in range(v.invoicing.TOTAL_STEP_CENTS):
        targets.append(("step", rest, 0))
    return targets


def _usage_cents_wanted(world, i, j, cal):
    """Usage charge (cents) that puts this month's invoice on a chosen edge."""
    v = _vendor()
    cat = world["catalog"]
    account = cat.accounts[world["accounts"][i]]
    base = cat.plans[account.signup_plan].base_fee_cents
    tax_bp = cat.tax_bp[account.region]
    floor = v.invoicing.MINIMUM_CHARGE_CENTS
    lowest_discount = min(t for t, _ in v.invoicing.VOLUME_DISCOUNTS)
    targets = _cent_targets()
    kind, a, b = targets[(j + cal.index + world["seed"]) % len(targets)]
    if kind == "minimum" and base >= floor:
        kind, a = "step", (j + cal.index) % v.invoicing.TOTAL_STEP_CENTS
    start = max(floor - base, 0) + 700 + 37 * ((j + cal.index) % 50)
    if kind == "taxhalf":
        for usage in range(start, min(start + 4000, lowest_discount)):
            product = (base + usage) * tax_bp
            if product % 10000 == 5000 and (product // 10000) % 2 == a:
                return usage
        kind, a = "step", (j + cal.index) % v.invoicing.TOTAL_STEP_CENTS
    if kind == "discount":
        threshold = sorted(t for t, _ in v.invoicing.VOLUME_DISCOUNTS)[a]
        return threshold + b
    if kind == "minimum":
        return floor + a - base
    for usage in range(start, start + 200):          # gross with a chosen rest
        taxable = base + usage
        tax = v.arith.scale(taxable, tax_bp, 10000, v.invoicing.TAX_MODE)
        if (taxable + tax) % v.invoicing.TOTAL_STEP_CENTS == a:
            return usage
    return start


def _scenario_cents(world, rng, day, cal, i, j, out):
    v = _vendor()
    if cal.dom == 3:
        out[0].append(_pin(world, i, meter="api", units=1000))
    if cal.dom == 20:
        wanted = _usage_cents_wanted(world, i, j, cal)
        run_day = _next_issue_day(cal.first + cal.length)
        account = world["accounts"][i]
        month = v.dates.month_of(day)

        def charged(units):
            trial = v.loader.Usage("trial", day, account, "api", units)
            book = _book(world, i, run_day, [trial])
            for invoice in reversed(book.invoices):
                if invoice.month == month:
                    return invoice.usage
            return 0

        low, high = 1, 1 << 23
        while low < high:
            middle = (low + high) // 2
            if charged(middle) >= wanted:
                high = middle
            else:
                low = middle + 1
        if charged(low) == wanted:
            _count(world, "cent_targets_hit")
        else:
            _count(world, "cent_targets_missed")
        out[0].append(_pin(world, i, meter="api", units=low))
    _prompt(world, i, day)


PAY_DATE_ACTIONS = ["early_last", "early_missed", "short_by_one", "on_due", "day_late",
                    "split", "on_issue", "credit_part", "early_last", "credit_all"]


def _scenario_pay_dates(world, rng, day, cal, i, j, out):
    v = _vendor()
    _monthly_api(world, i, cal, out, 30000)
    invoice = _new_invoice(world, i, day)
    if invoice is None:
        return
    memo = world["memo"].setdefault(i, {})
    turn = memo.get("turn", (j + world["seed"]) % len(PAY_DATE_ACTIONS))
    memo["turn"] = turn + 1
    action = PAY_DATE_ACTIONS[turn % len(PAY_DATE_ACTIONS)]
    early = v.ledger.EARLY_PAYMENT_DAYS
    if action == "early_last":
        _schedule(world, day + early, i, "settle")
    elif action == "early_missed":
        _schedule(world, day + early + 1, i, "settle")
    elif action == "short_by_one":
        _schedule(world, day + 2, i, "settle_minus", 1)
        _schedule(world, day + early + 3, i, "settle")
    elif action == "on_due":
        _schedule(world, invoice.due, i, "settle")
    elif action == "day_late":
        _schedule(world, invoice.due + 1, i, "settle")
    elif action == "split":
        _schedule(world, day + 3, i, "split", 60)
    elif action == "on_issue":
        _schedule(world, day, i, "settle")
    elif action == "credit_part":
        _schedule(world, day + 1, i, "settle_plus_share", 5)
    elif action == "credit_all":
        _schedule(world, day + 1, i, "settle_plus_share", 30)


def _scenario_floor(world, rng, day, cal, i, j, out):
    v = _vendor()
    _monthly_api(world, i, cal, out, 30000)
    if _new_invoice(world, i, day) is None:
        return
    memo = world["memo"].setdefault(i, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    floor = v.dunning.DUNNING_CENTS
    _schedule(world, day + 7, i, "owed_minus", [floor - 1, floor][turn % 2])


def _scenario_suspension(world, rng, day, cal, i, j, out):
    v = _vendor()
    L = v.ledger
    out[0].append(_pin(world, i, meter="api", units=(_allowance(world, i, "api") + 30000) // 28))
    out[0].append(_pin(world, i, meter="storage", units=5))
    memo = world["memo"].setdefault(i, {})
    phase = memo.get("phase", 0)
    episode = memo.get("episode", j + world["seed"])
    if phase == 0:
        invoice = _new_invoice(world, i, day)
        if invoice is not None:
            low = L.SUSPENSION_CENTS
            _schedule(world, day + 7, i, "owed_minus", [low - 1, low, low + 1500][episode % 3])
            memo["due"] = invoice.due
            memo["phase"] = 1
    elif phase == 1:
        if day == memo["due"] + L.SUSPENSION_DAYS + 2:
            run = _next_issue_day(day + 3)
            memo["pay_down"] = [run - 2, run - 1, run, day + 5][episode % 4]
            memo["phase"] = 2
    elif phase == 2:
        if day == memo["pay_down"]:
            top = L.REACTIVATION_CENTS
            _schedule(world, day, i, "overdue_minus", [top, top + 1][(episode // 4 + episode) % 2])
            _schedule(world, day + 3, i, "settle")
            memo["until"] = day + 3
            memo["phase"] = 3
    elif phase == 3:
        if day > memo["until"] and _is_issue_day(day):
            _schedule(world, day + 1, i, "settle")
            memo["episode"] = episode + 1
            memo["phase"] = 4
    elif phase == 4:
        if _is_issue_day(day):
            memo["phase"] = 0
            _scenario_suspension_restart(world, i, day, memo)


def _scenario_suspension_restart(world, i, day, memo):
    v = _vendor()
    invoice = _new_invoice(world, i, day)
    if invoice is not None:
        low = v.ledger.SUSPENSION_CENTS
        _schedule(world, day + 7, i, "owed_minus", [low - 1, low, low + 1500][memo["episode"] % 3])
        memo["due"] = invoice.due
        memo["phase"] = 1


def _scenario_resumptions(world, rng, day, cal, i, j, out):
    """Suspended twice and restored twice between two consecutive invoice runs."""
    v = _vendor()
    L = v.ledger
    out[0].append(_pin(world, i, meter="api", units=(_allowance(world, i, "api") + 30000) // 28))
    out[0].append(_pin(world, i, meter="storage", units=5))
    memo = world["memo"].setdefault(i, {})
    phase = memo.get("phase", 0)
    if phase == 0:
        # Nothing is paid until an invoice run finds the account suspended. The
        # day after that run the arrears are paid down to a small remainder, so
        # service returns two days after the run with the new invoice still open.
        if _is_issue_day(day - 1):
            book = _book(world, i, day)
            if (day in book.suspended_days and book.invoices
                    and book.invoices[-1].issued == day - 1):
                keep = (v.dunning.DUNNING_CENTS + L.REACTIVATION_CENTS + 1) // 2
                _schedule(world, day, i, "overdue_minus", keep)
                memo["due"] = book.invoices[-1].due
                memo["phase"] = 1
    elif phase == 1:
        # The new invoice passes its due date unpaid. The remainder is old enough
        # by then, so the account is suspended again; two days later all is paid.
        if day > memo["due"]:
            if day in _book(world, i, day).suspended_days or day > memo["due"] + 6:
                _schedule(world, day + 2, i, "settle")
                memo["phase"] = 2
    elif phase == 2:
        # The next invoice carries both resumptions; it is paid at once and the
        # account starts over.
        if _is_issue_day(day):
            _schedule(world, day + 1, i, "settle")
            memo["phase"] = 0


def _scenario_fee_timing(world, rng, day, cal, i, j, out):
    v = _vendor()
    _monthly_api(world, i, cal, out, 30000)
    invoice = _new_invoice(world, i, day)
    if invoice is None:
        return
    memo = world["memo"].setdefault(i, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    _schedule(world, invoice.due + v.ledger.LATE_FEE_GRACE_DAYS + turn % 3, i, "settle")


def _fee_balances():
    """Open balances around the minimum fee and on rounding ties."""
    v = _vendor()
    L = v.ledger

    def fee(balance):
        return v.arith.scale(balance, L.LATE_FEE_BP, 10000, L.LATE_FEE_MODE)

    low = 1
    while fee(low + 1) < L.LATE_FEE_MINIMUM_CENTS:
        low += 1
    high = low + 1
    while fee(high) <= L.LATE_FEE_MINIMUM_CENTS:
        high += 1
    found = [low, low + 1, high - 1, high]
    for parity in (0, 1):
        balance = high
        while not ((balance * L.LATE_FEE_BP) % 10000 == 5000
                   and (balance * L.LATE_FEE_BP // 10000) % 2 == parity):
            balance += 1
        found.append(balance)
    return found


def _scenario_fee_amount(world, rng, day, cal, i, j, out):
    v = _vendor()
    _monthly_api(world, i, cal, out, 100000)
    invoice = _new_invoice(world, i, day)
    if invoice is None:
        return
    memo = world["memo"].setdefault(i, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    balances = _fee_balances()
    _schedule(world, day + 7, i, "owed_minus", balances[turn % len(balances)])
    _schedule(world, invoice.due + v.ledger.LATE_FEE_GRACE_DAYS + 3, i, "settle")


def _scenario_never_pays(world, rng, day, cal, i, j, out):
    if (j + cal.index) % 2 == 0:
        if j % 2 == 0:
            _monthly_api(world, i, cal, out, 30000)
        elif cal.dom == 3 or (day == world["start"] and cal.dom > 3):
            out[0].append(_pin(world, i, meter="api", units=100))


def _loyalty_pattern():
    L = _vendor().ledger
    return (["on_time"] * (L.SILVER_STREAK - 1) + ["late"] + ["on_time"] * L.SILVER_STREAK
            + ["late"] + ["on_time"] * (L.GOLD_STREAK + 1) + ["late"])


def _scenario_loyalty(world, rng, day, cal, i, j, out):
    _monthly_api(world, i, cal, out, 30000)
    invoice = _new_invoice(world, i, day)
    if invoice is None:
        return
    memo = world["memo"].setdefault(i, {})
    pattern = _loyalty_pattern()
    turn = memo.get("turn", ((j + world["seed"]) % 3) * (len(pattern) // 3))
    memo["turn"] = turn + 1
    late = pattern[turn % len(pattern)] == "late"
    _schedule(world, invoice.due + (1 if late else 0), i, "settle")


_SCENARIOS = {
    "units": _scenario_units, "plan": _scenario_plan, "lapse": _scenario_lapse,
    "cents": _scenario_cents, "pay_dates": _scenario_pay_dates, "floor": _scenario_floor,
    "suspension": _scenario_suspension, "resumptions": _scenario_resumptions,
    "fee_timing": _scenario_fee_timing,
    "fee_amount": _scenario_fee_amount, "never_pays": _scenario_never_pays,
    "loyalty": _scenario_loyalty,
}

# 48 slots; the seed rotates which probe account gets which slot.
SCENARIO_SLOTS = [
    "units", "pay_dates", "suspension", "cents", "units", "loyalty", "plan", "fee_timing",
    "units", "suspension", "lapse", "pay_dates", "floor", "resumptions", "never_pays", "fee_amount",
    "suspension", "cents", "units", "pay_dates", "loyalty", "plan", "lapse", "suspension",
    "units", "fee_timing", "pay_dates", "floor", "cents", "never_pays", "suspension", "loyalty",
    "units", "plan", "fee_amount", "pay_dates", "lapse", "suspension", "resumptions", "cents",
    "floor", "fee_timing", "pay_dates", "loyalty", "never_pays", "plan", "fee_amount", "lapse",
]


def _probe_rows(world, rng, day, out):
    cal = _calendar(day)
    slots = len(SCENARIO_SLOTS)
    for j, i in enumerate(world["probes"]):
        name = SCENARIO_SLOTS[(j + world["seed"]) % slots]
        _SCENARIOS[name](world, rng, day, cal, i, j, out)


# ---- scripted ordinary accounts -------------------------------------------------
# Customers who use the service for one month and leave without paying, and very
# large customers who pay a day or two after the due date.

def _departure_plan(world, i, k):
    """Usage for one day that ends, months later, in an invoice of nothing but a trifling fee."""
    v = _vendor()
    account = world["accounts"][i]
    day = world["start"] + 1 + k % 6
    last = world["start"] + world["days"] - 1
    meters = world["meters"]
    wanted = (k + world["seed"]) % 3
    fallback = None
    for step in range(72):
        meter = meters[(k + step) % len(meters)]
        units = min(5000000, _allowance(world, i, meter) + 9000 + 23000 * ((step * 7 + k) % 72))
        record = v.loader.Usage("x", day, account, meter, units)
        book = v.ledger.simulate(world["catalog"], account, [record], [], [], last)
        zero = [invoice for invoice in book.invoices if invoice.total == 0]
        if fallback is None:
            fallback = (day, meter, units, None)
        if zero and zero[0].issued <= last - 24:
            if wanted == 0:
                return (day, meter, units, zero[0].issued)
            wanted -= 1
            fallback = (day, meter, units, zero[0].issued)
    return fallback


def _extra_departed(world, rng, day, cal, i, k, out):
    memo = world["memo"].setdefault(i, {})
    if "plan" not in memo:
        memo["plan"] = _departure_plan(world, i, k)
    first, meter, units, nothing_due = memo["plan"]
    if day == first:
        out[0].append(_pin(world, i, meter=meter, units=units))
    if nothing_due is None:
        return
    after = (k + world["seed"]) // 3 % 3
    if after == 1 and day == nothing_due + 9:
        _schedule(world, day, i, "settle")           # pays everything, long after leaving
    elif after == 2 and day > nothing_due + 20:
        _monthly_api(world, i, cal, out, 30000, dom=9)   # comes back and pays on time
        if _is_issue_day(day):
            _schedule(world, day + 2, i, "settle")


def _extra_standing(world, rng, day, cal, i, k, out):
    if cal.dom == 3 or (day == world["start"] and cal.dom > 3):
        out[0].append(_pin(world, i, meter="api", units=_allowance(world, i, "api") + BIG_API_UNITS))
    invoice = _new_invoice(world, i, day)
    if invoice is None:
        return
    floor = _vendor().dunning.DUNNING_CENTS
    memo = world["memo"].setdefault(i, {})
    turn = memo.get("turn", k + world["seed"])
    memo["turn"] = turn + 1
    left, settle_after = [(floor - 1, 6), (floor, 6), (floor + 1, 2), (0, 3), (0, 4)][turn % 5]
    if left:
        _schedule(world, invoice.due - 1, i, "owed_minus", left)
    _schedule(world, invoice.due + settle_after, i, "settle")


_EXTRA = {"departed": _extra_departed, "standing": _extra_standing}


def _extra_rows(world, rng, day, out):
    cal = _calendar(day)
    for k, i in enumerate(world["extras"]):
        _EXTRA[EXTRA_KINDS[k % len(EXTRA_KINDS)]](world, rng, day, cal, i, k, out)


# ---- engine interface --------------------------------------------------------

def base_records(world, rng, date, scale):
    world["scale"] = scale
    day = datetime.date.fromisoformat(date).toordinal()
    world["today"] = day
    if world["start"] is None:
        world["start"] = day
        world["start_index"] = _calendar(day).index
    usage, changes, payments = [], [], []
    _ordinary_usage(world, rng, day, scale, usage)
    _ordinary_plan_changes(world, rng, day, scale, changes)
    if world["probe"]:
        _probe_rows(world, rng, day, (usage, changes, payments))
    if world["extras"]:
        _extra_rows(world, rng, day, (usage, changes, payments))
    if _is_issue_day(day):
        _ordinary_payers(world, rng, day, scale)
    _sloppy_payers(world, rng, day, scale)
    _run_agenda(world, rng, day, payments)
    return {"usage.csv": usage, "plan_changes.csv": changes, "payments.csv": payments}


def _other(rng, options, current):
    if len(options) < 2:
        return options[0]
    value = options[rng.below(len(options))]
    if value == current:
        value = options[(options.index(value) + 1 + rng.below(len(options) - 1)) % len(options)]
    return value


def _other_account(world, rng, current, active_only=True):
    """Another ordinary account: one in use today, or any taking part."""
    pool = world["active"]
    if not active_only or len(pool) < 2:
        accounts = world["accounts"]
        pool = [accounts[i] for i in _eligible(world, world["scale"])]
    if len(pool) < 2:
        return pool[0]
    account = pool[rng.below(len(pool))]
    while account == current:
        account = pool[rng.below(len(pool))]
    return account


def _other_number(rng, top, current):
    if top < 2:
        return 1
    value = 1 + rng.below(top - 1)
    if value >= int(current):
        value += 1
    return value


def revise(world, rng, file, row):
    new = dict(row)
    kind = rng.below(100)
    both = rng.below(100) < 20
    if file == "usage.csv":
        if kind < 60:
            new["units"] = _other_number(rng, UNIT_MAX[new["meter"]], new["units"])
            if both:
                new["account_id"] = _other_account(world, rng, new["account_id"])
        elif kind < 80:
            new["account_id"] = _other_account(world, rng, new["account_id"])
            if both:
                new["meter"] = _other(rng, world["meters"], new["meter"])
        else:
            new["meter"] = _other(rng, world["meters"], new["meter"])
            if both:
                new["units"] = _other_number(rng, UNIT_MAX[new["meter"]], new["units"])
    elif file == "plan_changes.csv":
        if kind < 60:
            new["plan"] = _other(rng, world["plans"], new["plan"])
        else:
            new["account_id"] = _other_account(world, rng, new["account_id"], False)
    else:
        if kind < 60:
            new["amount_cents"] = _other_number(rng, 2 * int(new["amount_cents"]) + 1,
                                                new["amount_cents"])
        else:
            new["account_id"] = _other_account(world, rng, new["account_id"])
    return new
