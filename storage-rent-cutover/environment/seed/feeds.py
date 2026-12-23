"""Storage facility feeds: move-ins, move-outs and transfers, then the tenants' payments.

Two phases per event date. First the rentals: an occupancy model in which free
units are let to tenants and leases end after a while; it keeps its own view
of who holds which unit, corrected every day from the records as they were
finally delivered (observe()). Then the payments: every tenant's account is
rebuilt with the program's own code from the rentals and payments recorded so
far, and exact amounts are paid on chosen days. The program package is
imported from vendor/ next to this file (or from STOREROLL_DIR).

The engine's `scale` knob selects the scenario: `scale >= 1000` is the
ordinary scenario of the sample (values and days away from every edge of the
rules, payer habits), `scale < 1000` the pressure scenario of the hidden
histories (edges on purpose, scripted payment scenarios, probe tenants).
"""
import datetime
import math
import os
import sys
import types

FILES = ["rentals.csv", "payments.csv"]

HEADERS = {
    "rentals.csv": ["id", "version", "event_date", "cancelled", "tenant", "unit", "kind", "rent_cents"],
    "payments.csv": ["id", "version", "event_date", "cancelled", "tenant", "amount_cents"],
}

MOVE_COLUMNS = {"rentals.csv": ["tenant", "unit"], "payments.csv": ["tenant"]}

EXTRA_KNOBS = {}

ORDINARY_FULL = 1000
RESERVED_UNITS = 8             # the last units of units.csv: only the probes rent them
RESERVED_TENANTS = 4           # the last tenants of tenants.csv: the probe tenants
LET_ONE_IN = 12                # chance per day that a free unit is let
STAY_MIN, STAY_SPAN = 35, 330  # ordinary stays
MAX_UNITS = 3

_MASK = (1 << 64) - 1
_V = None


def _mix(z):
    z &= _MASK
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK
    return z ^ (z >> 31)


def _vendor():
    global _V
    if _V is None:
        root = os.environ.get("STOREROLL_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor")
        if root not in sys.path:
            sys.path.insert(0, root)
        keep = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            from storeroll import accounts, arith, chasing, dates, leases, loader, refdata, statements
        finally:
            sys.dont_write_bytecode = keep
        _V = types.SimpleNamespace(accounts=accounts, arith=arith, chasing=chasing, dates=dates,
                                   leases=leases, loader=loader, refdata=refdata, statements=statements)
    return _V


# ---- world -------------------------------------------------------------------

def load_world(config_dir):
    v = _vendor()
    facility = v.refdata.load(config_dir)
    units = sorted(facility.units)
    tenants = list(facility.tenants)
    return {
        "facility": facility,
        "units": units[:-RESERVED_UNITS], "reserved_units": units[-RESERVED_UNITS:],
        "tenants": tenants[:-RESERVED_TENANTS], "probe_tenants": tenants[-RESERVED_TENANTS:],
        "scale": ORDINARY_FULL, "seed": 0, "start": None, "days": 0,
    }


def configure(world, knobs, seed, start_date, days):
    world["scale"] = int(knobs.get("scale", ORDINARY_FULL))
    world["seed"] = int(seed)
    world["start"] = datetime.date.fromisoformat(start_date).toordinal()
    world["days"] = int(days)
    world["holder"] = {}           # unit -> tenant, as the program will see it
    world["ends"] = {}             # unit -> planned move-out day
    world["pending"] = []          # today's final rental records, applied the next day
    world["truth"] = {"rentals": [], "payments": {}}
    world["agenda"], world["memo"], world["stats"] = {}, {}, {}
    world["cache"] = None


def _pressure(world):
    return world["scale"] < 1000


def observe(world, file, event_date, payload):
    """Final content of one record, as the program will see it."""
    if payload is None:
        return
    v = _vendor()
    day = datetime.date.fromisoformat(event_date).toordinal()
    rid = payload.get("_id", "")
    if file == "rentals.csv":
        record = v.loader.Rental(rid, day, payload["tenant"], payload["unit"], payload["kind"],
                                 int(payload["rent_cents"]))
        world["truth"]["rentals"].append(record)
        world["pending"].append(record)
    else:
        world["truth"]["payments"].setdefault(payload["tenant"], []).append(
            v.loader.Payment(rid, day, payload["tenant"], int(payload["amount_cents"])))
    world["cache"] = None


def _apply_pending(world):
    """Bring the occupancy view in line with yesterday's records, in the program's order."""
    v = _vendor()
    order = v.leases.KIND_ORDER
    for record in sorted(world["pending"], key=lambda r: (r.day, order[r.kind], r.id)):
        held = world["holder"].get(record.unit)
        if record.kind == "OUT":
            if held == record.tenant:
                del world["holder"][record.unit]
                world["ends"].pop(record.unit, None)
        elif held is None:
            world["holder"][record.unit] = record.tenant
    world["pending"] = []


def _units_of(world, tenant):
    return [u for u, t in world["holder"].items() if t == tenant]


def _rent_for(world, unit, x, pressure):
    base = world["facility"].units[unit].list_rent_cents
    if pressure:
        return max(100, base + (x % 2001) - 1000)          # any cent value around the list rent
    return base - 100 * (x % 3)                            # whole dollars


def _activity(world, rng, day, pressure):
    rentals = []
    cal = datetime.date.fromordinal(day)
    holder, ends = world["holder"], world["ends"]
    # move-outs that were planned for today
    for unit in sorted(ends):
        if ends[unit] == day and unit in holder:
            rentals.append({"tenant": holder[unit], "unit": unit, "kind": "OUT", "rent_cents": 0})
    leaving = set(r["unit"] for r in rentals)
    # an occasional transfer: a tenant leaves one unit for a free one the same day
    free = [u for u in world["units"] if u not in holder and u not in leaving]
    if free and rng.below(100) < (30 if pressure else 6):
        occupied = [u for u in world["units"] if u in holder and u not in leaving]
        if occupied:
            old = occupied[rng.below(len(occupied))]
            new = free[rng.below(len(free))]
            tenant = holder[old]
            rentals.append({"tenant": tenant, "unit": old, "kind": "OUT", "rent_cents": 0})
            rentals.append({"tenant": tenant, "unit": new, "kind": "IN",
                            "rent_cents": _rent_for(world, new, rng.next(), pressure)})
            ends[new] = day + STAY_MIN + rng.below(STAY_SPAN)
            leaving.add(old)
            free.remove(new)
    # new lets
    counts = {}
    for t in holder.values():
        counts[t] = counts.get(t, 0) + 1
    if not pressure and cal.day == 1:
        free = []                                  # ordinary: nobody moves in on the 1st
    for unit in free:
        if rng.below(LET_ONE_IN) != 0:
            continue
        x = rng.next()
        pool = world["tenants"]
        tenant = pool[x % len(pool)]
        if counts.get(tenant, 0) >= MAX_UNITS:
            continue
        counts[tenant] = counts.get(tenant, 0) + 1
        rentals.append({"tenant": tenant, "unit": unit, "kind": "IN",
                        "rent_cents": _rent_for(world, unit, x >> 16, pressure)})
        stay = STAY_MIN + (x >> 40) % STAY_SPAN
        if pressure and (x >> 8) % 7 == 0:
            stay = 1 + (x >> 12) % 6                    # a stay of a few days
        ends[unit] = day + stay
    if pressure:
        # the same unit vacated and let again on one day, and a second move-in that must lose
        if leaving and rng.below(3) == 0:
            unit = sorted(leaving)[rng.below(len(leaving))]
            tenant = world["tenants"][rng.below(len(world["tenants"]))]
            rentals.append({"tenant": tenant, "unit": unit, "kind": "IN",
                            "rent_cents": _rent_for(world, unit, rng.next(), True)})
            ends[unit] = day + STAY_MIN + rng.below(STAY_SPAN)
        if holder and rng.below(4) == 0:
            taken = sorted(holder)
            unit = taken[rng.below(len(taken))]
            tenant = world["tenants"][rng.below(len(world["tenants"]))]
            rentals.append({"tenant": tenant, "unit": unit, "kind": "IN",
                            "rent_cents": _rent_for(world, unit, rng.next(), True)})
    return rentals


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
    pressure = _pressure(world)
    if file == "payments.csv":
        if kind < 60 or not pressure:
            new["amount_cents"] = _other_number(rng, 2 * int(new["amount_cents"]) + 1, new["amount_cents"])
        else:
            others = [t for t in world["tenants"] if t != new["tenant"]]
            new["tenant"] = others[rng.below(len(others))]
        return new
    if new["kind"] == "IN" and (kind < 60 or not pressure):
        new["rent_cents"] = _rent_for(world, new["unit"], rng.next(), pressure)
        if new["rent_cents"] == row["rent_cents"]:
            new["rent_cents"] += 100
    elif kind < 80 or not pressure:
        others = [t for t in world["tenants"] if t != new["tenant"]]
        new["tenant"] = others[rng.below(len(others))]
    else:
        others = [u for u in world["units"] if u != new["unit"]]
        new["unit"] = others[rng.below(len(others))]
    return new


# ---- tenant accounts ------------------------------------------------------------

# Ordinary tenants pay only on these days of the month. With statements issued on
# the 7th and due on the 21st, none of them is a run day, an early-payment edge,
# a due date or the day after it, a first late-fee day or an overlock day.
SAFE_DAYS_OF_MONTH = [2, 3, 10, 11, 16, 17, 28]
PROMPT_OFFSETS = [3, 4, 9, 10]            # days after the statement run
PARTIAL_FIRST = [3, 4, 9, 10]
SLOPPY_ONE_IN = 4
HABIT_CYCLE = ["prompt", "prompt", "late", "partial", "prompt", "sloppy", "late", "comeback",
               "prompt", "partial", "nonpayer", "prompt", "late", "comeback", "prompt", "sloppy"]


def _leases(world):
    if world["cache"] is None:
        v = _vendor()
        built = v.leases.build(world["truth"]["rentals"], world["facility"])
        by_tenant = {}
        for lease in built:
            by_tenant.setdefault(lease.tenant, []).append(lease)
        world["cache"] = by_tenant
    return world["cache"]


def _account(world, t, day):
    v = _vendor()
    return v.accounts.simulate(t, _leases(world).get(t, []), world["truth"]["payments"].get(t, []), day)


def _open(account):
    return [st for st in account.statements if st.settled is None]


def _to_settle(account, day):
    v = _vendor()
    return sum(v.accounts.amount_to_settle(st, day) for st in _open(account))


def _owed(account):
    return sum(st.total - st.paid for st in _open(account))


def _overdue(account, day):
    return sum(st.total - st.paid for st in _open(account) if day > st.due)


def _clear_of_edges(remainder, noise):
    v = _vendor()
    for edge in (v.chasing.FLOOR_CENTS, v.accounts.RELEASE_CENTS, v.accounts.LOCK_CENTS):
        if edge - 600 <= remainder <= edge + 600:
            remainder = edge + 601 + noise % 900
    return remainder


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


def _schedule(world, day, t, kind, arg=None):
    world["agenda"].setdefault(day, []).append((t, kind, arg))


def _new_statement(world, t, day):
    if not _is_run_day(day):
        return None
    account = _account(world, t, day)
    if account.statements and account.statements[-1].issued == day:
        return account.statements[-1]
    return None


def _run_agenda(world, day, payments, pin):
    for t, kind, arg in world["agenda"].pop(day, ()):
        account = _account(world, t, day)
        amounts = []
        if kind == "settle":
            amounts = [_to_settle(account, day)]
        elif kind == "settle_minus":
            amounts = [_to_settle(account, day) - arg]
        elif kind == "settle_plus_share":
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
                row = {"tenant": t, "amount_cents": amount}
                if pin:
                    row["_pin"] = 1
                payments.append(row)
                _count_stat(world, "payments_" + kind)


def _habit(world, n):
    return HABIT_CYCLE[n % len(HABIT_CYCLE)]


def _ordinary_payers(world, day):
    for n, t in enumerate(world["tenants"]):
        habit = _habit(world, n)
        x = _mix(world["seed"] * 7919 + day * 131 + n)
        memo = world["memo"].setdefault(t, {})
        if habit in ("nonpayer", "comeback"):
            if "first_run" not in memo:
                if _new_statement(world, t, day) is None:
                    continue
                memo["first_run"] = day
                if habit == "comeback":
                    memo["comeback"] = _safe_day(day + 33 + x % 10)
                    _schedule(world, memo["comeback"], t, "settle")
                continue
            if "comeback" not in memo or day <= memo["comeback"]:
                continue
            habit = "prompt"
        if _new_statement(world, t, day) is None and not _open(_account(world, t, day)):
            continue
        if habit == "prompt":
            _schedule(world, day + PROMPT_OFFSETS[x % len(PROMPT_OFFSETS)], t, "settle")
        elif habit == "late":
            when = [_safe_day(day + 16), _safe_day(day + 21), _safe_day(day + 26), _safe_day(day + 26) + 1][x % 4]
            _schedule(world, when, t, "settle")
        elif habit == "partial":
            x, a = divmod(x, len(PARTIAL_FIRST))
            x, share = divmod(x, 51)
            _schedule(world, day + PARTIAL_FIRST[a], t, "part", (40 + share, x % 997))
            if x % 4:
                _schedule(world, _safe_day(day + 21), t, "settle")


def _sloppy_payers(world, day):
    if datetime.date.fromordinal(day).day not in SAFE_DAYS_OF_MONTH:
        return
    for n, t in enumerate(world["tenants"]):
        if _habit(world, n) != "sloppy":
            continue
        x = _mix(world["seed"] * 104729 + day * 17 + n)
        if x % SLOPPY_ONE_IN == 0 and _open(_account(world, t, day)):
            _schedule(world, day, t, "sloppy", (30 + (x >> 8) % 141, (x >> 20) % 997))


# ---- pressure scenarios -----------------------------------------------------------

PAY_DATE_ACTIONS = ["early_last", "early_missed", "short_by_one", "on_due", "day_late",
                    "split", "on_run_day", "credit_part", "early_last", "credit_all"]


def _scenario_pay_dates(world, day, t, j):
    v = _vendor()
    st = _new_statement(world, t, day)
    if st is None:
        return
    memo = world["memo"].setdefault(t, {})
    turn = memo.get("turn", (j + world["seed"]) % len(PAY_DATE_ACTIONS))
    memo["turn"] = turn + 1
    action = PAY_DATE_ACTIONS[turn % len(PAY_DATE_ACTIONS)]
    early = v.accounts.EARLY_DAYS
    if action == "early_last":
        _schedule(world, day + early, t, "settle")
    elif action == "early_missed":
        _schedule(world, day + early + 1, t, "settle")
    elif action == "short_by_one":
        _schedule(world, day + 2, t, "settle_minus", 1)
        _schedule(world, day + early + 3, t, "settle")
    elif action == "on_due":
        _schedule(world, st.due, t, "settle")
    elif action == "day_late":
        _schedule(world, st.due + 1, t, "settle")
    elif action == "split":
        _schedule(world, day + 3, t, "split", 60)
    elif action == "on_run_day":
        _schedule(world, day, t, "settle")
    elif action == "credit_part":
        _schedule(world, day + 1, t, "settle_plus_share", 5)
    elif action == "credit_all":
        _schedule(world, day + 1, t, "settle_plus_share", 30)


def _scenario_floor(world, day, t, j):
    v = _vendor()
    st = _new_statement(world, t, day)
    if st is None:
        return
    memo = world["memo"].setdefault(t, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    floor = v.chasing.FLOOR_CENTS
    _schedule(world, day + v.accounts.EARLY_DAYS + 2, t, "owed_minus", [floor - 1, floor][turn % 2])
    _schedule(world, st.due + v.chasing.STAGES[-1][0] + 2, t, "settle")


def _scenario_lock(world, day, t, j):
    """Left exactly at, below or above the overlock amount; later paid down to the release amount."""
    v = _vendor()
    A = v.accounts
    memo = world["memo"].setdefault(t, {})
    phase = memo.get("phase", 0)
    episode = memo.get("episode", j + world["seed"])
    if phase == 0:
        st = _new_statement(world, t, day)
        if st is not None and st.total > A.LOCK_CENTS + 1000:
            low = A.LOCK_CENTS
            _schedule(world, day + A.EARLY_DAYS + 2, t, "owed_minus", [low - 1, low, low + 900][episode % 3])
            memo["due"] = st.due
            memo["phase"] = 1
    elif phase == 1:
        if day == memo["due"] + A.LOCK_DAYS + 3:
            run = _next_run_day(day + 3)
            memo["pay_down"] = [run - 2, run - 1, run, day + 4][episode % 4]
            memo["phase"] = 2
    elif phase == 2:
        if day == memo["pay_down"]:
            top = A.RELEASE_CENTS
            _schedule(world, day, t, "overdue_minus", [top, top + 1][(episode // 4 + episode) % 2])
            _schedule(world, day + 3, t, "split", 30)      # two payments on one day, two statements open
            memo["until"] = day + 3
            memo["phase"] = 3
    elif phase == 3:
        if day > memo["until"] and _is_run_day(day):
            _schedule(world, day + 1, t, "settle")
            memo["episode"] = episode + 1
            memo["phase"] = 4
    elif phase == 4:
        if _is_run_day(day):
            memo["phase"] = 0
            _scenario_lock(world, day, t, j)


def _scenario_lock_day(world, day, t, j):
    """The overdue statement is paid the day before, on, or the day after the overlock threshold day."""
    v = _vendor()
    st = _new_statement(world, t, day)
    if st is None:
        return
    memo = world["memo"].setdefault(t, {})
    if day < memo.get("pending", 0):
        return
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    if turn % 2 == 0:
        _schedule(world, day + 2, t, "settle")
        return
    memo["pending"] = st.due + v.accounts.LOCK_DAYS - 1 + (turn // 2) % 3
    _schedule(world, memo["pending"], t, "settle")


def _scenario_releases(world, day, t, j):
    """Overlocked twice and released twice between two consecutive statement runs."""
    v = _vendor()
    A = v.accounts
    memo = world["memo"].setdefault(t, {})
    phase = memo.get("phase", 0)
    if phase == 0:
        if _is_run_day(day - 1):
            account = _account(world, t, day)
            if (day in account.locked_days and account.statements
                    and account.statements[-1].issued == day - 1):
                keep = (v.chasing.FLOOR_CENTS + A.RELEASE_CENTS + 1) // 2
                _schedule(world, day, t, "overdue_minus", keep)
                memo["due"] = account.statements[-1].due
                memo["phase"] = 1
    elif phase == 1:
        if day > memo["due"]:
            if day in _account(world, t, day).locked_days or day > memo["due"] + 6:
                _schedule(world, day + 2, t, "settle")
                memo["phase"] = 2
    elif phase == 2:
        if _is_run_day(day):
            _schedule(world, day + 1, t, "settle")
            memo["phase"] = 0


def _scenario_fee_timing(world, day, t, j):
    v = _vendor()
    st = _new_statement(world, t, day)
    if st is None:
        return
    memo = world["memo"].setdefault(t, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    _schedule(world, st.due + v.accounts.FEE_GRACE_DAYS + turn % 3, t, "settle")


def _fee_balances():
    """Open balances around the minimum fee and on half-cent ties, odd and even."""
    A = _vendor().accounts
    arith = _vendor().arith

    def fee(balance):
        return arith.scale(balance, A.FEE_BP, 10000, A.FEE_MODE)

    low = 1
    while fee(low + 1) < A.FEE_MINIMUM_CENTS:
        low += 1
    high = low + 1
    while fee(high) <= A.FEE_MINIMUM_CENTS:
        high += 1
    found = [low, low + 1, high - 1, high]
    for parity in (0, 1):
        balance = high
        while not ((balance * A.FEE_BP) % 10000 == 5000 and (balance * A.FEE_BP // 10000) % 2 == parity):
            balance += 1
        found.append(balance)
    return found


def _scenario_fee_amount(world, day, t, j):
    v = _vendor()
    st = _new_statement(world, t, day)
    if st is None:
        return
    memo = world["memo"].setdefault(t, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    balances = [b for b in _fee_balances() if b < st.total]
    if balances:
        _schedule(world, day + v.accounts.EARLY_DAYS + 2, t, "owed_minus", balances[turn % len(balances)])
    _schedule(world, st.due + v.accounts.FEE_GRACE_DAYS + 3, t, "settle")


def _scenario_standing(world, day, t, j):
    st = _new_statement(world, t, day)
    if st is None:
        return
    floor = _vendor().chasing.FLOOR_CENTS
    memo = world["memo"].setdefault(t, {})
    turn = memo.get("turn", j + world["seed"])
    memo["turn"] = turn + 1
    left, settle_after = [(floor - 1, 4), (floor, 4), (floor + 1, 1), (0, 2), (0, 3)][turn % 5]
    if left and st.total > left:
        _schedule(world, st.due - 1, t, "owed_minus", left)
    _schedule(world, st.due + settle_after, t, "settle")


def _scenario_never_pays(world, day, t, j):
    return


_SCENARIOS = {
    "pay_dates": _scenario_pay_dates, "floor": _scenario_floor, "lock": _scenario_lock,
    "lock_day": _scenario_lock_day, "releases": _scenario_releases,
    "fee_timing": _scenario_fee_timing, "fee_amount": _scenario_fee_amount,
    "standing": _scenario_standing, "never_pays": _scenario_never_pays,
}
SCENARIO_SLOTS = ["pay_dates", "lock", "standing", "fee_timing", "releases", "floor", "pay_dates",
                  "fee_amount", "lock", "lock_day", "standing", "pay_dates", "never_pays",
                  "fee_timing", "releases", "lock_day", "fee_amount", "lock", "pay_dates", "floor"]


# ---- probe tenants ------------------------------------------------------------------

def _departure_plan(world, t, k):
    """One short stay that ends, months later, in a statement of nothing at all."""
    v = _vendor()
    unit = world["reserved_units"][k]
    first = world["start"] + 2 + k % 5
    last = world["start"] + world["days"] - 1
    wanted = (k + world["seed"]) % 3
    fallback = None
    for step in range(120):
        stay = 6 + (step * 7 + k) % 25
        rent = 4000 + 137 * ((step * 11 + k * 5) % 160)
        rentals = [v.loader.Rental("a", first, t, unit, "IN", rent), v.loader.Rental("b", first + stay, t, unit, "OUT", 0)]
        built = v.leases.build(rentals, world["facility"])
        account = v.accounts.simulate(t, built, [], last)
        zero = [st for st in account.statements if st.total == 0]
        if fallback is None:
            fallback = (first, stay, rent, None)
        if zero and zero[0].issued <= last - 20:
            if wanted == 0:
                return (first, stay, rent, zero[0].issued)
            wanted -= 1
            fallback = (first, stay, rent, zero[0].issued)
    return fallback


def _departed(world, day, t, k, rentals):
    memo = world["memo"].setdefault(t, {})
    if "plan" not in memo:
        memo["plan"] = _departure_plan(world, t, k)
        if memo["plan"][3] is not None:
            _count_stat(world, "departures_ending_in_zero")
    first, stay, rent, nothing_due = memo["plan"]
    unit = world["reserved_units"][k]
    if day == first:
        rentals.append({"tenant": t, "unit": unit, "kind": "IN", "rent_cents": rent, "_pin": 1})
    if day == first + stay:
        rentals.append({"tenant": t, "unit": unit, "kind": "OUT", "rent_cents": 0, "_pin": 1})
    if nothing_due is not None and (k + world["seed"]) % 2 == 1 and day == nothing_due + 9:
        _schedule(world, day, t, "settle")           # pays everything, long after leaving


def _twins(world, day, pair, rentals):
    """Two tenants with three equal leases each, paid at once: a tie in the ranking."""
    units = world["reserved_units"][2:8]
    if day == world["start"] + 3:
        for n, t in enumerate(pair):
            for unit in units[3 * n:3 * n + 3]:
                rentals.append({"tenant": t, "unit": unit, "kind": "IN", "rent_cents": 31500, "_pin": 1})
    if _is_run_day(day):
        for t in pair:
            _schedule(world, day + 2, t, "settle")


# ---- engine interface ----------------------------------------------------------------

def base_records(world, rng, date, scale):
    day = datetime.date.fromisoformat(date).toordinal()
    if world.get("start") is None:
        configure(world, {"scale": scale}, 0, date, 1)
    world["scale"] = scale
    pressure = _pressure(world)
    _apply_pending(world)
    rentals = _activity(world, rng, day, pressure)
    payments = []
    if pressure:
        probes = world["probe_tenants"]
        for k, t in enumerate(probes[:2]):
            _departed(world, day, t, k, rentals)
        _twins(world, day, probes[2:], rentals)
        slots = len(SCENARIO_SLOTS)
        for j, t in enumerate(world["tenants"]):
            _SCENARIOS[SCENARIO_SLOTS[(j + world["seed"]) % slots]](world, day, t, j)
    else:
        if _is_run_day(day):
            _ordinary_payers(world, day)
        _sloppy_payers(world, day)
    _run_agenda(world, day, payments, pressure)
    return {"rentals.csv": rentals, "payments.csv": payments}
