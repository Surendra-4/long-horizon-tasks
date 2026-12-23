"""Inventory feeds with supplier payments: the true movements, the payments, and how a
correction changes a record.

Two phases per event date. First the stock movements, exactly as in the
inventory vendor edition (stages 1 and 2). Then the payments to suppliers:
every supplier's account is rebuilt with the program's own code from the
receipts and payments recorded so far (reported back through observe()) and
exact amounts are paid on chosen days. In the ordinary scenario suppliers
follow a fixed payer habit and pay only on days away from every edge of the
ledger; in the pressure scenario they run scripted boundary scenarios. Four
extra SKUs (one supplier each, never stocked by the movement model) serve the
ledger probes: two are bought once and never paid, so that their accounts run
down to a statement of nothing; two are bought in quantities that make their
statements equal every month (a tie in the ranking).

Stateless per event date. Every stocked (warehouse, sku) item has a demand
rate, a replenishment cycle and a long on/off season, all derived from its
position in the config files.

The engine's `scale` knob selects the scenario, because it is the only knob
the engine passes through:

    scale >= 1000   ordinary: values stay away from the program's thresholds
                    (prices in 50-cent steps, small receipts only in the local
                    warehouse and in sizes that divide the handling fee, one
                    receipt per item and day, bulk lines far above the bulk
                    limit, count losses clearly inside or outside tolerance,
                    only SKUs ordered in whole packs).
                    Volume = scale / 2000 of the ordinary item set, which is
                    70% of the full one.
    scale < 1000    pressure: values sit on and around every threshold, lots
                    of one item share a date, and probe items are driven to
                    exact boundary states. Volume = scale / 100.

A sequence asks for the pressure scenario with a profile such as
{"base": "mixed", "scale": 100}.
"""

import bisect
import datetime
import math
import os

FILES = ["receipts.csv", "shipments.csv", "adjustments.csv", "payments.csv"]

HEADERS = {
    "receipts.csv": ["id", "version", "event_date", "cancelled", "warehouse", "sku", "qty", "unit_cost_cents"],
    "shipments.csv": ["id", "version", "event_date", "cancelled", "warehouse", "sku", "qty"],
    "adjustments.csv": ["id", "version", "event_date", "cancelled", "warehouse", "sku", "qty_delta", "reason"],
    "payments.csv": ["id", "version", "event_date", "cancelled", "supplier", "amount_cents"],
}

# Columns whose change moves a record from one report group to another.
MOVE_COLUMNS = {
    "receipts.csv": ["warehouse", "sku"],
    "shipments.csv": ["warehouse", "sku"],
    "adjustments.csv": ["warehouse", "sku"],
    "payments.csv": ["supplier"],
}

ORDINARY_FULL = 2000
ORDINARY_ITEM_PERCENT = 70   # share of the stocked items the ordinary scenario uses at full scale
PRESSURE_FULL = 100

STOCKED_PERCENT = 75
ALWAYS_ON_PERCENT = 30
ADJUSTMENTS_PER_1000_ITEMS = 150
STRAY_ADJUSTMENT_PERCENT = 10
DEFAULT_QTY_MAX = 120
QTY_LIMIT = 20000              # no quantity in any feed goes above this (see the feed contract)

SMALL_ORDINARY = [1, 2, 3, 4, 5, 6, 9, 10, 12, 15, 18]
BULK_ORDINARY = [400, 450, 500, 600]
# (unit cost, units) whose product is exactly the audit value limit

_MASK = (1 << 64) - 1


def _mix(z):
    z &= _MASK
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK
    return z ^ (z >> 31)


def _rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        lines = f.read().split("\n")
    return [line.split(",") for line in lines[1:] if line]


def load_world(config_dir):
    wh_rows = _rows(os.path.join(config_dir, "warehouses.csv"))
    warehouses = [row[0] for row in wh_rows]
    local = [i for i, row in enumerate(wh_rows) if row[2] == "local"]
    sku_rows = [row for row in _rows(os.path.join(config_dir, "skus.csv")) if row[0] not in LEDGER_SKUS]
    skus = [row[0] for row in sku_rows]
    standard = {row[0]: int(row[3]) for row in sku_rows}
    shelf = [int(row[7]) for row in sku_rows]

    items, rate, qty_max, period, phase, target = [], [], [], [], [], []
    season, duty, season_phase, slow, fast = [], [], [], [], []
    n_skus = len(skus)
    for wi in range(len(warehouses)):
        for si in range(n_skus):
            k = wi * n_skus + si
            h = _mix(0x51ED270B + 7919 * k)
            if h % 100 >= STOCKED_PERCENT:
                continue
            h = _mix(h + 0x2545F4914F6CDD1D)
            tier = h % 100
            spread = (h >> 8) % 1000
            if tier < 25:
                r = 20 + spread % 21
                p = 1 + (h >> 30) % 3
            elif tier < 70:
                r = 6 + spread % 11
                p = 1 + (h >> 30) % 5
            else:
                r = 1 + spread % 5
                p = 5 + (h >> 30) % 8
            qmax = 12 + (h >> 20) % 229
            supply = 76 + (h >> 36) % 33
            if (h >> 44) % 10 == 0:
                supply = 118 + (h >> 48) % 13     # a few items are bought well ahead of demand
            h2 = _mix(h + 0x9E3779B97F4A7C15)
            length = 50 + h2 % 91
            if (h2 >> 8) % 100 < ALWAYS_ON_PERCENT:
                on = length
            else:
                on = length * (55 + (h2 >> 16) % 36) // 100
            items.append((wi, si))
            rate.append(r)
            qty_max.append(qmax)
            period.append(p)
            phase.append((h2 >> 24) % p)
            target.append(r * (1 + qmax) * p * supply)
            season.append(length)
            duty.append(on)
            season_phase.append((h2 >> 32) % length)
            slow.append(tier >= 70)
            fast.append(tier < 25)

    n = len(items)
    order = sorted(range(n), key=lambda j: (_mix(2 * j + 1), j))
    whole_packs = [int(row[5]) % int(row[4]) == 0 for row in sku_rows]
    plain = [j for j in order if whole_packs[items[j][1]]]
    index = {}
    for j, (wi, si) in enumerate(items):
        index[(warehouses[wi], skus[si])] = j
    world = {
        "warehouses": warehouses, "local": local, "skus": skus, "standard": standard, "shelf": shelf,
        "items": items, "rate": rate, "qty_max": qty_max, "period": period,
        "phase": phase, "target": target, "season": season, "duty": duty,
        "season_phase": season_phase, "slow": slow, "fast": fast, "order": order, "index": index,
        "plain": plain, "scale": ORDINARY_FULL, "eligible": {},
    }
    _ledger_world(world, config_dir)
    return world


def _scenario(scale):
    """(pressure?, volume numerator, volume denominator)."""
    if scale >= 1000:
        return False, min(scale, ORDINARY_FULL) * ORDINARY_ITEM_PERCENT, ORDINARY_FULL * 100
    return True, scale, PRESSURE_FULL


def _eligible(world, scale):
    found = world["eligible"].get(scale)
    if found is None:
        pressure, num, den = _scenario(scale)
        n = len(world["items"])
        count = -(-n * min(num, den) // den)
        # the ordinary scenario leaves out SKUs whose minimum order quantity is not in whole packs
        found = sorted((world["order"] if pressure else world["plain"])[:max(1, count)])
        world["eligible"][scale] = found
    return found


def _count(rng, per_million):
    whole, part = divmod(per_million, 1000000)
    return whole + (1 if rng.below(1000000) < part else 0)


def _round50(cents):
    return max(50, (cents + 25) // 50 * 50)


def _ordinary_cost(world, rng, sku, local):
    std = world["standard"][sku]
    x = rng.below(1000)
    if local and x < 40:
        return _round50(std * 4)
    if local and x < 80:
        return _round50(std // 5)
    return _round50(std * rng.between(88, 112) // 100)


def _pressure_cost(world, rng, sku):
    std = world["standard"][sku]
    x = rng.below(100)
    if x < 6:
        return max(1, std * rng.between(235, 252) // 100 + rng.between(-1, 1))
    if x < 12:
        return max(1, std * rng.between(38, 42) // 100 + rng.between(-1, 1))
    if x < 15:
        return max(1, std * 250 // 100 + rng.between(0, 1))
    if x < 18:
        return max(1, -(-std * 40 // 100) - rng.between(0, 1))
    return max(1, std * rng.between(850, 1150) // 1000)


def base_records(world, rng, date, scale):
    world["scale"] = scale
    pressure, num, den = _scenario(scale)
    warehouses, skus = world["warehouses"], world["skus"]
    items, rate, qty_max = world["items"], world["rate"], world["qty_max"]
    period, phase, target = world["period"], world["phase"], world["target"]
    season, duty, season_phase = world["season"], world["duty"], world["season_phase"]
    local, fast = world["local"], world["fast"]
    eligible = _eligible(world, scale)
    boost = max(num, den)
    ordinal = datetime.date.fromisoformat(date).toordinal()

    in_season = [j for j in eligible if (ordinal + season_phase[j]) % season[j] < duty[j]]

    receipts = []
    lot_today = set()   # ordinary: at most one new lot per item and day
    for j in in_season:
        if (ordinal + phase[j]) % period[j] != 0:
            continue
        wi, si = items[j]
        total = _count(rng, target[j] * boost // den * rng.between(800, 1200) // 2)
        if total == 0:
            continue
        if pressure:
            if rng.below(100) < 10:
                qtys = [rng.between(1, 22)]
            else:
                parts = min(1 + 4 * total // (1 + qty_max[j]), 1 + rng.weighted([40, 40, 20]))
                shares = [rng.between(1, 100) for _ in range(parts)]
                whole = sum(shares)
                qtys = [total * share // whole for share in shares]
                for k in range(total - sum(qtys)):
                    qtys[k] += 1
            for qty in qtys:
                if qty > 0:
                    receipts.append({"warehouse": warehouses[wi], "sku": skus[si], "qty": qty,
                                     "unit_cost_cents": _pressure_cost(world, rng, skus[si])})
        else:
            if wi in local and rng.below(100) < 9:
                qty = SMALL_ORDINARY[rng.below(len(SMALL_ORDINARY))]
            else:
                qty = max(25, total)
                if world["shelf"][si] and rng.below(100) < 10:
                    qty *= 6      # an occasional large buy of a perishable SKU, some of which expires
            receipts.append({"warehouse": warehouses[wi], "sku": skus[si], "qty": qty,
                             "unit_cost_cents": _ordinary_cost(world, rng, skus[si], wi in local)})
            lot_today.add((wi, si))

    shipments = []
    if in_season:
        cumulative = []
        acc = 0
        for j in in_season:
            acc += rate[j]
            cumulative.append(acc)
        for _ in range(_count(rng, acc * 100 * boost // den * rng.between(900, 1100))):
            x = rng.next()
            x, r = divmod(x, acc)
            j = in_season[bisect.bisect_right(cumulative, r)]
            x, kind = divmod(x, 100)
            if pressure and kind < 4:
                x, anywhere = divmod(x, 100)
                if anywhere < 40:
                    j = eligible[x % len(eligible)]
                x, near = divmod(x, 2)
                qty = 296 + x % 9 if near else BULK_ORDINARY[x % len(BULK_ORDINARY)]
            elif not pressure and kind < 6 and fast[j]:
                qty = BULK_ORDINARY[x % len(BULK_ORDINARY)]
            else:
                qty = 1 + x % qty_max[j]
            wi, si = items[j]
            shipments.append({"warehouse": warehouses[wi], "sku": skus[si], "qty": qty})

    adjustments = []
    n_wh = len(warehouses)
    others = [w for w in range(n_wh) if w not in local]
    per_million = len(eligible) * ADJUSTMENTS_PER_1000_ITEMS * boost // den * rng.between(800, 1200)
    for _ in range(_count(rng, per_million)):
        x = rng.next()
        x, a = divmod(x, len(eligible))
        j = eligible[a]
        wi, si = items[j]
        x, stray = divmod(x, 100)
        if stray < STRAY_ADJUSTMENT_PERCENT and others:
            # the same sku in another warehouse, never a local one (kept clean for probes)
            x, hop = divmod(x, len(others))
            wi = others[hop] if others[hop] != wi else others[(hop + 1) % len(others)]
        x, kind = divmod(x, 100)
        if kind < 50:
            x, sign = divmod(x, 100)
            if sign >= 60:
                delta = 1 + x % 15
            elif pressure:
                x, small = divmod(x, 100)
                delta = -(1 + x % 6) if small < 40 else -(7 + x % 64)
            else:
                x, small = divmod(x, 100)
                delta = -(1 + x % 2) if small < 60 else -(25 + x % 36)
            reason = "COUNT"
        elif kind < 70:
            delta = -(1 + x % 40)
            if pressure and x % 7 == 0:
                delta = 1 + x % 12
            reason = "DAMAGE"
        elif kind < 90:
            delta = 1 + x % max(1, qty_max[j] // 4)
            if pressure and x % 5 == 0:
                delta = -(1 + x % 30)
            reason = "RETURN"
        else:
            delta = -(20 + x % 381)
            reason = "SCRAP"
        if not pressure and delta > 0:
            if (wi, si) in lot_today:
                delta, reason = -(1 + delta % 40), "DAMAGE"
            else:
                lot_today.add((wi, si))
        adjustments.append({"warehouse": warehouses[wi], "sku": skus[si],
                            "qty_delta": delta, "reason": reason})

    payments = _ledger_records(world, ordinal, pressure, receipts)
    return {"receipts.csv": receipts, "shipments.csv": shipments, "adjustments.csv": adjustments,
            "payments.csv": payments}


def _other_number(rng, top, current):
    if top < 2:
        return 1
    value = 1 + rng.below(top - 1)
    if value >= int(current):
        value += 1
    return value


def _qty_top(world, row):
    j = world["index"].get((row["warehouse"], row["sku"]))
    return world["qty_max"][j] if j is not None else DEFAULT_QTY_MAX


def _cost(world, rng, row):
    if _scenario(world["scale"])[0]:
        return _pressure_cost(world, rng, row["sku"])
    local = world["warehouses"].index(row["warehouse"]) in world["local"]
    return _ordinary_cost(world, rng, row["sku"], local)


def _move(world, rng, new):
    """Changes the warehouse, the sku or both, staying on stocked items."""
    warehouses, skus, items = world["warehouses"], world["skus"], world["items"]
    eligible = _eligible(world, world["scale"])
    same_wh = rng.below(100) < 60
    for _ in range(40):
        wi, si = items[eligible[rng.below(len(eligible))]]
        if same_wh and warehouses[wi] != new["warehouse"]:
            continue
        if warehouses[wi] == new["warehouse"] and skus[si] == new["sku"]:
            continue
        new["warehouse"], new["sku"] = warehouses[wi], skus[si]
        return
    wi, si = items[eligible[rng.below(len(eligible))]]
    new["warehouse"], new["sku"] = warehouses[wi], skus[si]


def revise(world, rng, file, row):
    new = dict(row)
    kind = rng.below(100)
    both = rng.below(100) < 20
    ordinary = not _scenario(world["scale"])[0]
    if file == "payments.csv":
        if kind < 60 or ordinary:
            new["amount_cents"] = _other_number(rng, 2 * int(new["amount_cents"]) + 1, new["amount_cents"])
        else:
            others = [s for s in world["host_suppliers"] if s != new["supplier"]]
            new["supplier"] = others[rng.below(len(others))]
        return new
    if file == "receipts.csv":
        if kind < 35:
            if ordinary:
                new["qty"] = min(QTY_LIMIT, 25 + rng.below(2 * int(new["qty"]) + 5))
            else:
                new["qty"] = _other_number(rng, min(QTY_LIMIT, 2 * int(new["qty"]) + 5), new["qty"])
            if both:
                new["unit_cost_cents"] = _cost(world, rng, new)
        elif kind < 65 or ordinary:
            cost = _cost(world, rng, new)
            if cost == int(new["unit_cost_cents"]):
                cost += 50
            new["unit_cost_cents"] = cost
        else:
            _move(world, rng, new)
            new["unit_cost_cents"] = _cost(world, rng, new)
    elif file == "shipments.csv":
        if kind < 55:
            new["qty"] = _other_number(rng, min(240, _qty_top(world, new)), new["qty"])
        else:
            _move(world, rng, new)
            if both:
                new["qty"] = _other_number(rng, min(240, _qty_top(world, new)), new["qty"])
    else:
        size = abs(int(new["qty_delta"]))
        if kind < 40:
            if ordinary:
                bigger = 25 + rng.below(36) if size >= 25 else 1 + rng.below(2)
                if bigger == size:
                    bigger += 1 if size >= 25 else (1 if size == 1 else -1)
                size = bigger
            else:
                size = _other_number(rng, min(QTY_LIMIT, 2 * size + 5), size)
            new["qty_delta"] = size if int(new["qty_delta"]) > 0 else -size
        elif kind < 55:
            if ordinary:
                new["qty_delta"] = -size if size < 3 or size >= 25 else -(25 + size)
                new["reason"] = "COUNT"
            else:
                new["qty_delta"] = -int(new["qty_delta"])
        elif kind < 65:
            new["reason"] = "DAMAGE" if int(new["qty_delta"]) < 0 else "RETURN"
            if new["reason"] == row["reason"]:
                new["reason"] = "SCRAP" if int(new["qty_delta"]) < 0 else "COUNT"
        elif ordinary and int(new["qty_delta"]) > 0:
            new["qty_delta"] = size + 1
        else:
            _move(world, rng, new)
    return new


# ---- supplier payments -------------------------------------------------------
# The ledger rules live in the program package, which is imported from vendor/
# next to this file (or from STOCKREP_DIR) to size every payment exactly.

LEDGER_SKUS = ["PK4417", "FS3308", "EL8826", "HY6075"]   # bought only by the ledger probes
EXTRA_KNOBS = {}

# Ordinary suppliers pay only on these days of the month. With statements issued
# on the 5th and due on the 29th (1st of March after February), none of them is
# a run day, an early-payment edge, a due date or the day after it, a first or
# second late-charge day or a stop day.
SAFE_DAYS_OF_MONTH = [6, 7, 17, 18, 22, 24, 26]
PROMPT_OFFSETS = [1, 3, 6, 12, 17]          # days after the statement run
PARTIAL_FIRST = [1, 2, 12, 13, 17, 19]
SLOPPY_ONE_IN = 4
# payer habit of each stocked supplier, in supplier order (ordinary scenario)
HABITS = ["prompt", "late", "nonpayer", "prompt", "partial", "sloppy", "prompt", "nonpayer",
          "late", "prompt", "partial", "comeback", "prompt", "late", "sloppy", "comeback",
          "prompt", "partial", "comeback"]
_V = None


def _vendor():
    global _V
    if _V is None:
        import sys
        import types
        root = os.environ.get("STOCKREP_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor")
        if root not in sys.path:
            sys.path.insert(0, root)
        keep = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            from stockrep import accounts, arith, chasing, costing, dates, edition, loader, refdata, statements
        finally:
            sys.dont_write_bytecode = keep
        _V = types.SimpleNamespace(accounts=accounts, arith=arith, chasing=chasing, costing=costing,
                                   dates=dates, edition=edition, loader=loader, refdata=refdata,
                                   statements=statements)
    return _V


def _ledger_world(world, config_dir):
    v = _vendor()
    ref = v.refdata.load(config_dir)
    world["ref"] = ref
    probe_suppliers = sorted(set(ref.skus[s].supplier for s in LEDGER_SKUS))
    world["probe_suppliers"] = probe_suppliers
    world["host_suppliers"] = [s for s in ref.suppliers if s not in probe_suppliers]
    world["probe_sku"] = {ref.skus[s].supplier: s for s in LEDGER_SKUS}
    world["local_wh"] = world["warehouses"][world["local"][0]]
    world["truth"] = {"receipts": {}, "payments": {}}
    world["agenda"], world["memo"], world["stats"] = {}, {}, {}
    world["seed"], world["start"], world["days"] = 0, None, 0


def configure(world, knobs, seed, start_date, days):
    world["seed"] = int(seed)
    world["start"] = datetime.date.fromisoformat(start_date).toordinal()
    world["days"] = int(days)
    world["truth"] = {"receipts": {}, "payments": {}}
    world["agenda"], world["memo"], world["stats"] = {}, {}, {}


def observe(world, file, event_date, payload):
    """Final content of one record, as the program will see it."""
    if payload is None or file not in ("receipts.csv", "payments.csv"):
        return
    v = _vendor()
    day = datetime.date.fromisoformat(event_date).toordinal()
    ref = world["ref"]
    if file == "receipts.csv":
        sku = ref.skus[payload["sku"]]
        cost = v.costing.receipt_unit_cost(int(payload["unit_cost_cents"]), int(payload["qty"]),
                                           sku.standard_cost, ref.zones[payload["warehouse"]])
        world["truth"]["receipts"].setdefault(sku.supplier, []).append((day, int(payload["qty"]) * cost))
    else:
        world["truth"]["payments"].setdefault(payload["supplier"], []).append(
            v.loader.Payment(payload.get("_id", ""), day, payload["supplier"], int(payload["amount_cents"])))


def _count_stat(world, name):
    world["stats"][name] = world["stats"].get(name, 0) + 1


def _is_run_day(day):
    lag = _vendor().statements.RUN_LAG_DAYS
    return datetime.date.fromordinal(day - lag + 1).day == 1


def _next_run_day(day):
    while not _is_run_day(day):
        day += 1
    return day


def _safe_day(day):
    while datetime.date.fromordinal(day).day not in SAFE_DAYS_OF_MONTH:
        day += 1
    return day


def _account(world, s, day, extra=()):
    v = _vendor()
    receipts = world["truth"]["receipts"].get(s, [])
    if extra:
        receipts = receipts + list(extra)
    return v.accounts.simulate(s, receipts, world["truth"]["payments"].get(s, []), day)


def _open(account):
    return [st for st in account.statements if st.settled is None]


def _to_settle(account, day):
    v = _vendor()
    return sum(v.accounts.amount_to_settle(st, day) for st in _open(account))


def _owed(account):
    return sum(st.total - st.paid for st in _open(account))


def _overdue(account, day):
    return sum(st.total - st.paid for st in _open(account) if day > st.due)


def _clear_of_edges(remainder, rng_value):
    """Move a remainder that sits close to a collection threshold away from it."""
    v = _vendor()
    for edge in (v.chasing.FLOOR_CENTS, v.accounts.RELEASE_CENTS, v.accounts.STOP_CENTS):
        if edge - 2000 <= remainder <= edge + 2000:
            remainder = edge + 2001 + rng_value % 3000
    return remainder


def _schedule(world, day, s, kind, arg=None):
    world["agenda"].setdefault(day, []).append((s, kind, arg))


def _new_statement(world, s, day):
    if not _is_run_day(day):
        return None
    account = _account(world, s, day)
    if account.statements and account.statements[-1].issued == day:
        return account.statements[-1]
    return None


def _run_agenda(world, day, payments, pin):
    for s, kind, arg in world["agenda"].pop(day, ()):
        account = _account(world, s, day)
        amounts = []
        if kind == "settle":
            amounts = [_to_settle(account, day)]
        elif kind == "settle_minus":
            amounts = [_to_settle(account, day) - arg]
        elif kind == "settle_plus_share":      # settle and leave arg tenths of the newest total as credit
            due = _to_settle(account, day)
            if due > 0 and account.statements:
                amounts = [due + account.statements[-1].total * arg // 10]
        elif kind == "owed_minus":
            amounts = [_owed(account) - arg]
        elif kind == "overdue_minus":
            amounts = [_overdue(account, day) - arg]
        elif kind == "split":
            due = _to_settle(account, day)
            first = due * arg // 100
            amounts = [first, due - first]
        elif kind == "part":
            owed = _owed(account)
            if owed > 0:
                share, noise = arg
                remainder = _clear_of_edges(owed - owed * share // 100, noise)
                amounts = [owed - remainder if remainder < owed else _to_settle(account, day)]
        elif kind == "sloppy":
            owed = _owed(account)
            share, noise = arg
            if owed > 0:
                pay = max(1, owed * share // 100)
                if pay < owed:
                    pay = owed - _clear_of_edges(owed - pay, noise)
                amounts = [pay]
        for amount in amounts:
            if amount > 0:
                row = {"supplier": s, "amount_cents": amount}
                if pin:
                    row["_pin"] = 1
                payments.append(row)
                _count_stat(world, "payments_" + kind)


# ---- ordinary suppliers --------------------------------------------------------

def _ordinary_payers(world, day):
    """On a run day every stocked supplier is planned for, by its habit."""
    for n, s in enumerate(world["host_suppliers"]):
        habit = HABITS[n % len(HABITS)]
        x = _mix(world["seed"] * 7919 + day * 131 + n)
        memo = world["memo"].setdefault(s, {})
        if habit in ("nonpayer", "comeback"):
            if "first_run" not in memo:
                if _new_statement(world, s, day) is None:
                    continue
                memo["first_run"] = day
                if habit == "comeback":
                    memo["comeback"] = _safe_day(day + 47 + x % 12)
                    _schedule(world, memo["comeback"], s, "settle")
                continue
            if "comeback" not in memo or day <= memo["comeback"]:
                continue
            habit = "prompt"
        if habit == "prompt":
            _schedule(world, day + PROMPT_OFFSETS[x % len(PROMPT_OFFSETS)], s, "settle")
        elif habit == "late":
            when = [_safe_day(day + 27), _safe_day(day + 33), _safe_day(day + 40), _safe_day(day + 40) + 1][x % 4]
            _schedule(world, when, s, "settle")
        elif habit == "partial":
            x, a = divmod(x, len(PARTIAL_FIRST))
            x, share = divmod(x, 51)
            _schedule(world, day + PARTIAL_FIRST[a], s, "part", (40 + share, x % 997))
            if x % 4:
                later = _safe_day(day + 25) if PARTIAL_FIRST[a] < 12 else _safe_day(day + 34)
                _schedule(world, later, s, "settle")


def _sloppy_payers(world, day):
    if datetime.date.fromordinal(day).day not in SAFE_DAYS_OF_MONTH:
        return
    for n, s in enumerate(world["host_suppliers"]):
        x = _mix(world["seed"] * 104729 + day * 17 + n)
        if HABITS[n % len(HABITS)] == "sloppy" and x % SLOPPY_ONE_IN == 0:
            _schedule(world, day, s, "sloppy", (30 + (x >> 8) % 141, (x >> 20) % 997))


# ---- pressure scenarios ----------------------------------------------------------

PAY_DATE_ACTIONS = ["early_last", "early_missed", "short_by_one", "on_due", "day_late",
                    "split", "on_run_day", "credit_part", "early_last", "credit_all"]


def _scenario_pay_dates(world, day, s, j):
    v = _vendor()
    st = _new_statement(world, s, day)
    if st is None:
        return
    memo = world["memo"].setdefault(s, {})
    turn = memo.get("turn", (j + world["seed"]) % len(PAY_DATE_ACTIONS))
    memo["turn"] = turn + 1
    action = PAY_DATE_ACTIONS[turn % len(PAY_DATE_ACTIONS)]
    early = v.accounts.EARLY_DAYS
    if action == "early_last":
        _schedule(world, day + early, s, "settle")
    elif action == "early_missed":
        _schedule(world, day + early + 1, s, "settle")
    elif action == "short_by_one":
        _schedule(world, day + 2, s, "settle_minus", 1)
        _schedule(world, day + early + 3, s, "settle")
    elif action == "on_due":
        _schedule(world, st.due, s, "settle")
    elif action == "day_late":
        _schedule(world, st.due + 1, s, "settle")
    elif action == "split":
        _schedule(world, day + 3, s, "split", 60)
    elif action == "on_run_day":
        _schedule(world, day, s, "settle")
    elif action == "credit_part":
        _schedule(world, day + 1, s, "settle_plus_share", 5)
    elif action == "credit_all":
        _schedule(world, day + 1, s, "settle_plus_share", 30)


def _scenario_floor(world, day, s, j):
    v = _vendor()
    st = _new_statement(world, s, day)
    if st is None:
        return
    memo = world["memo"].setdefault(s, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    floor = v.chasing.FLOOR_CENTS
    _schedule(world, day + 12, s, "owed_minus", [floor - 1, floor][turn % 2])
    _schedule(world, st.due + v.chasing.STAGES[0][0] + 2, s, "settle")


def _scenario_stop(world, day, s, j):
    """Left exactly at, below or above the stop amount; later paid down to the release amount."""
    v = _vendor()
    A = v.accounts
    memo = world["memo"].setdefault(s, {})
    phase = memo.get("phase", 0)
    episode = memo.get("episode", j + world["seed"])
    if phase == 0:
        st = _new_statement(world, s, day)
        if st is not None:
            low = A.STOP_CENTS
            _schedule(world, day + 12, s, "owed_minus", [low - 1, low, low + 3500][episode % 3])
            memo["due"] = st.due
            memo["phase"] = 1
    elif phase == 1:
        if day == memo["due"] + A.STOP_DAYS + 2:
            run = _next_run_day(day + 3)
            memo["pay_down"] = [run - 2, run - 1, run, day + 5][episode % 4]
            memo["phase"] = 2
    elif phase == 2:
        if day == memo["pay_down"]:
            top = A.RELEASE_CENTS
            _schedule(world, day, s, "overdue_minus", [top, top + 1][(episode // 4 + episode) % 2])
            _schedule(world, day + 3, s, "settle")
            memo["until"] = day + 3
            memo["phase"] = 3
    elif phase == 3:
        if day > memo["until"] and _is_run_day(day):
            _schedule(world, day + 1, s, "settle")
            memo["episode"] = episode + 1
            memo["phase"] = 4
    elif phase == 4:
        if _is_run_day(day):
            memo["phase"] = 0
            _scenario_stop(world, day, s, j)


def _scenario_stop_day(world, day, s, j):
    """The overdue statement is paid the day before, on, or the day after the stop day."""
    v = _vendor()
    st = _new_statement(world, s, day)
    if st is None:
        return
    memo = world["memo"].setdefault(s, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    if day < memo.get("pending", 0):      # the payment around the stop day settles this one too
        return
    if turn % 2 == 0:       # every other statement is settled at once so the next one starts clean
        _schedule(world, day + 2, s, "settle")
        return
    memo["pending"] = st.due + v.accounts.STOP_DAYS - 1 + (turn // 2) % 3
    _schedule(world, memo["pending"], s, "settle")


def _scenario_releases(world, day, s, j):
    """Stopped twice and released twice between two consecutive statement runs."""
    v = _vendor()
    A = v.accounts
    memo = world["memo"].setdefault(s, {})
    phase = memo.get("phase", 0)
    if phase == 0:
        if _is_run_day(day - 1):
            account = _account(world, s, day)
            if (day in account.on_stop_days and account.statements
                    and account.statements[-1].issued == day - 1):
                keep = (v.chasing.FLOOR_CENTS + A.RELEASE_CENTS + 1) // 2
                _schedule(world, day, s, "overdue_minus", keep)
                memo["due"] = account.statements[-1].due
                memo["phase"] = 1
    elif phase == 1:
        if day > memo["due"]:
            if day in _account(world, s, day).on_stop_days or day > memo["due"] + 6:
                _schedule(world, day + 2, s, "settle")
                memo["phase"] = 2
    elif phase == 2:
        if _is_run_day(day):
            _schedule(world, day + 1, s, "settle")
            memo["phase"] = 0


def _scenario_charge_timing(world, day, s, j):
    v = _vendor()
    st = _new_statement(world, s, day)
    if st is None:
        return
    memo = world["memo"].setdefault(s, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    _schedule(world, st.due + v.accounts.CHARGE_GRACE_DAYS + turn % 3, s, "settle")


def _charge_balances():
    """Open balances around the minimum charge and on rounding edges."""
    A = _vendor().accounts
    arith = _vendor().arith

    def charge(balance):
        return arith.scale(balance, A.CHARGE_BP, 10000, A.CHARGE_MODE)

    low = 1
    while charge(low + 1) < A.CHARGE_MINIMUM_CENTS:
        low += 1
    high = low + 1
    while charge(high) <= A.CHARGE_MINIMUM_CENTS:
        high += 1
    found = [low, low + 1, high - 1, high]
    smallest = math.gcd(A.CHARGE_BP, 10000)
    balance = high + 1
    while (balance * A.CHARGE_BP) % 10000 != smallest:      # just over a whole cent
        balance += 1
    found.append(balance)
    balance = high + 1
    while (balance * A.CHARGE_BP) % 10000 != 0:      # exactly whole cents
        balance += 1
    found.append(balance)
    return found


def _scenario_charge_amount(world, day, s, j):
    v = _vendor()
    st = _new_statement(world, s, day)
    if st is None:
        return
    memo = world["memo"].setdefault(s, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    balances = _charge_balances()
    _schedule(world, day + 12, s, "owed_minus", balances[turn % len(balances)])
    _schedule(world, st.due + v.accounts.CHARGE_GRACE_DAYS + 3, s, "settle")


def _scenario_standing(world, day, s, j):
    """Pays just before the due date and leaves the floor, one cent less or more, for a few days."""
    st = _new_statement(world, s, day)
    if st is None:
        return
    floor = _vendor().chasing.FLOOR_CENTS
    memo = world["memo"].setdefault(s, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    left, settle_after = [(floor - 1, 6), (floor, 6), (floor + 1, 2), (0, 3), (0, 5)][turn % 5]
    if left:
        _schedule(world, st.due - 1, s, "owed_minus", left)
    _schedule(world, st.due + settle_after, s, "settle")


def _scenario_never_pays(world, day, s, j):
    return


_SCENARIOS = {
    "pay_dates": _scenario_pay_dates, "floor": _scenario_floor, "stop": _scenario_stop,
    "stop_day": _scenario_stop_day, "releases": _scenario_releases,
    "charge_timing": _scenario_charge_timing, "charge_amount": _scenario_charge_amount,
    "standing": _scenario_standing, "never_pays": _scenario_never_pays,
}
# the seed rotates which stocked supplier gets which slot
SCENARIO_SLOTS = ["pay_dates", "stop", "standing", "charge_timing", "releases", "floor", "pay_dates",
                  "charge_amount", "stop", "stop_day", "standing", "pay_dates", "never_pays",
                  "charge_timing", "releases", "stop_day", "charge_amount", "stop", "pay_dates", "floor"]


def _departure_plan(world, s, k):
    """One receipt that ends, months later, in a statement of nothing at all."""
    v = _vendor()
    ref = world["ref"]
    sku = world["probe_sku"][s]
    std = ref.skus[sku].standard_cost
    day = world["start"] + 1 + k % 6
    last = world["start"] + world["days"] - 1
    wanted = (k + world["seed"]) % 3
    fallback = None
    for step in range(90):
        qty = 20 + (step * 37 + k * 11) % 1400
        cents = qty * v.costing.receipt_unit_cost(std, qty, std, ref.zones[world["local_wh"]])
        account = v.accounts.simulate(s, [(day, cents)], [], last)
        zero = [st for st in account.statements if st.total == 0]
        if fallback is None:
            fallback = (day, qty, None)
        if zero and zero[0].issued <= last - 24:
            if wanted == 0:
                return (day, qty, zero[0].issued)
            wanted -= 1
            fallback = (day, qty, zero[0].issued)
    return fallback


def _departed(world, day, s, k, receipts):
    memo = world["memo"].setdefault(s, {})
    if "plan" not in memo:
        memo["plan"] = _departure_plan(world, s, k)
        if memo["plan"][2] is not None:
            _count_stat(world, "departures_ending_in_zero")
    first, qty, nothing_due = memo["plan"]
    if day == first:
        sku = world["probe_sku"][s]
        receipts.append({"warehouse": world["local_wh"], "sku": sku, "qty": qty,
                         "unit_cost_cents": world["standard"].get(sku, world["ref"].skus[sku].standard_cost),
                         "_pin": 1})
    if nothing_due is None:
        return
    after = (k + world["seed"]) // 3 % 3
    if after == 1 and day == nothing_due + 9:
        _schedule(world, day, s, "settle")           # pays everything, long after leaving


TWIN_RECEIPT_DAYS = (2, 9, 16, 23)        # days of the month the twins receive goods
TWIN_SCALE = 5


def _twins(world, day, pair, receipts):
    """Two suppliers whose statements are equal every month, paid at once: a tie in the ranking."""
    ref = world["ref"]
    skus = [world["probe_sku"][s] for s in pair]
    costs = [ref.skus[sku].standard_cost for sku in skus]
    g = math.gcd(costs[0], costs[1])
    qtys = [costs[1] // g * TWIN_SCALE, costs[0] // g * TWIN_SCALE]
    if datetime.date.fromordinal(day).day in TWIN_RECEIPT_DAYS:
        for sku, qty, cost in zip(skus, qtys, costs):
            receipts.append({"warehouse": world["local_wh"], "sku": sku, "qty": qty,
                             "unit_cost_cents": cost, "_pin": 1})
    if _is_run_day(day):
        for s in pair:
            _schedule(world, day + 3, s, "settle")


def _ledger_records(world, day, pressure, receipts):
    payments = []
    if world["start"] is None:
        world["start"] = day
    if pressure:
        departed, twins = world["probe_suppliers"][:2], world["probe_suppliers"][2:]
        for k, s in enumerate(departed):
            _departed(world, day, s, k + world["seed"] % 2, receipts)
        _twins(world, day, twins, receipts)
        slots = len(SCENARIO_SLOTS)
        for j, s in enumerate(world["host_suppliers"]):
            _SCENARIOS[SCENARIO_SLOTS[(j + world["seed"]) % slots]](world, day, s, j)
    else:
        if _is_run_day(day):
            _ordinary_payers(world, day)
        _sloppy_payers(world, day)
    _run_agenda(world, day, payments, pressure)
    return payments
