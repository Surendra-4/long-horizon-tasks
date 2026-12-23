"""Deterministic generator of daily feed deliveries.

Generic engine: a pipeline module (feeds.py) supplies the true events and how
a correction changes a payload; this module decides ids, versions,
cancellations, arrival dates, repeats of rows, row order, header-only files
and repeated runs, always inside the feed rules.

Integer arithmetic only. No use of random, hash() or set iteration, so the
same arguments give the same bytes on every machine.
"""

import datetime

MASK = (1 << 64) - 1
GOLDEN = 0x9E3779B97F4A7C15
WINDOW = 3

DEFAULT_SCALE = 2000

KNOBS = ("late", "dup", "revise", "max_versions", "stale", "drop_version",
         "cancel", "uncancel", "quiet_file", "repeat", "scale", "edge")

PROFILES = {
    "ordinary": {
        "late": [880, 90, 20, 10], "dup": 15, "revise": 40, "max_versions": 3,
        "stale": 150, "drop_version": 100, "cancel": 20, "uncancel": 200,
        "quiet_file": 30, "repeat": 70, "scale": DEFAULT_SCALE, "edge": 0,
    },
    "late_only": {
        "late": [250, 250, 200, 300], "dup": 0, "revise": 0, "max_versions": 1,
        "stale": 0, "drop_version": 0, "cancel": 0, "uncancel": 0,
        "quiet_file": 0, "repeat": 0, "scale": DEFAULT_SCALE, "edge": 0,
    },
    "dups_repeats": {
        "late": [650, 170, 100, 80], "dup": 250, "revise": 30, "max_versions": 2,
        "stale": 0, "drop_version": 0, "cancel": 0, "uncancel": 0,
        "quiet_file": 0, "repeat": 500, "scale": DEFAULT_SCALE, "edge": 0,
    },
    "versions": {
        "late": [600, 200, 100, 100], "dup": 20, "revise": 350, "max_versions": 5,
        "stale": 400, "drop_version": 300, "cancel": 0, "uncancel": 0,
        "quiet_file": 0, "repeat": 50, "scale": DEFAULT_SCALE, "edge": 0,
    },
    "cancels": {
        "late": [600, 200, 100, 100], "dup": 20, "revise": 60, "max_versions": 4,
        "stale": 300, "drop_version": 300, "cancel": 300, "uncancel": 350,
        "quiet_file": 0, "repeat": 50, "scale": DEFAULT_SCALE, "edge": 0,
    },
    "quiet_boundary": {
        "late": [400, 200, 150, 250], "dup": 20, "revise": 40, "max_versions": 3,
        "stale": 100, "drop_version": 50, "cancel": 30, "uncancel": 200,
        "quiet_file": 250, "repeat": 150, "scale": DEFAULT_SCALE, "edge": 1,
    },
    "mixed": {
        "late": [450, 200, 150, 200], "dup": 120, "revise": 250, "max_versions": 5,
        "stale": 350, "drop_version": 250, "cancel": 150, "uncancel": 350,
        "quiet_file": 120, "repeat": 300, "scale": DEFAULT_SCALE, "edge": 1,
    },
    "soak": {
        "late": [650, 180, 90, 80], "dup": 50, "revise": 100, "max_versions": 4,
        "stale": 250, "drop_version": 150, "cancel": 60, "uncancel": 300,
        "quiet_file": 50, "repeat": 120, "scale": DEFAULT_SCALE, "edge": 1,
    },
}

# Filled by generate(): things that cannot be seen from the deliveries alone.
LAST_STATS = {}


def mix64(z):
    z &= MASK
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
    return z ^ (z >> 31)


class Rng:
    """SplitMix64 stream. Rng(seed, *keys) gives an independent stream per key tuple."""

    __slots__ = ("state",)

    def __init__(self, seed, *keys):
        s = mix64(int(seed) + GOLDEN)
        for k in keys:
            s = mix64(s ^ mix64(int(k) * GOLDEN + 0x632BE59BD9B4E019))
        self.state = s

    def next(self):
        self.state = s = (self.state + GOLDEN) & MASK
        z = ((s ^ (s >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def below(self, n):
        return self.next() % n

    def between(self, lo, hi):
        return lo + self.next() % (hi - lo + 1)

    def chance(self, permille):
        return self.next() % 1000 < permille

    def pick(self, seq):
        return seq[self.next() % len(seq)]

    def weighted(self, weights):
        x = self.next() % sum(weights)
        for i, w in enumerate(weights):
            if x < w:
                return i
            x -= w
        return len(weights) - 1

    def shuffle(self, items):
        for i in range(len(items) - 1, 0, -1):
            j = self.next() % (i + 1)
            items[i], items[j] = items[j], items[i]


def resolve_profile(profile, own_profiles=None, extra_knobs=None):
    """A profile name, or a dict of knobs (optionally with "base": name).

    A pipeline may bring its own named profiles (looked up first) and extra
    integer knobs with their defaults; both are optional.
    """
    own_profiles = own_profiles or {}
    extra_knobs = extra_knobs or {}

    def named(name):
        found = dict(PROFILES["ordinary"]) if name in own_profiles else {}
        found.update(own_profiles[name] if name in own_profiles else PROFILES[name])
        return found

    if isinstance(profile, str):
        knobs = named(profile)
    else:
        knobs = named(profile.get("base", "ordinary"))
        for k, v in profile.items():
            if k != "base":
                knobs[k] = v
    for k in knobs:
        if k not in KNOBS and k not in extra_knobs:
            raise ValueError("unknown profile knob: %s" % k)
    for k in extra_knobs:
        knobs[k] = int(knobs.get(k, extra_knobs[k]))
    late = [int(w) for w in knobs["late"]]
    if len(late) != WINDOW + 1 or min(late) < 0 or sum(late) <= 0:
        raise ValueError("late must be %d non-negative weights" % (WINDOW + 1))
    knobs["late"] = late
    for k in KNOBS:
        if k != "late":
            knobs[k] = int(knobs[k])
    if knobs["max_versions"] < 1:
        raise ValueError("max_versions must be at least 1")
    return knobs


def _in_edge_zone(ordinal):
    """Last three days of a month, or the first day of one."""
    d = datetime.date.fromordinal(ordinal)
    if d.day == 1:
        return True
    return datetime.date.fromordinal(ordinal + WINDOW).month != d.month


_STEP_DELAY = [300, 450, 150, 100]


def generate(feeds, config_dir, profile, seed, start_date, days):
    """Returns a list of deliveries: {"date", "files": {name: csv_text}, "repeat"}."""
    knobs = resolve_profile(profile, getattr(feeds, "PROFILES", None),
                            getattr(feeds, "EXTRA_KNOBS", None))
    seed = int(seed)
    days = int(days)
    world = feeds.load_world(config_dir)
    configure = getattr(feeds, "configure", None)
    if configure is not None:
        configure(world, dict(knobs), seed, start_date, days)
    observe = getattr(feeds, "observe", None)
    files = list(feeds.FILES)
    headers = {f: list(feeds.HEADERS[f]) for f in files}
    move_columns = getattr(feeds, "MOVE_COLUMNS", {})
    start = datetime.date.fromisoformat(start_date).toordinal()
    last = days - 1
    dates = [datetime.date.fromordinal(start + i).isoformat() for i in range(days)]

    late = knobs["late"]
    late_total = sum(late)
    late_cut = [late[0], late[0] + late[1], late[0] + late[1] + late[2]]
    p_dup = knobs["dup"]
    p_revise = knobs["revise"]
    p_cancel = knobs["cancel"]
    p_uncancel = knobs["uncancel"]
    p_stale = knobs["stale"]
    p_drop = knobs["drop_version"]
    max_versions = knobs["max_versions"]
    edge = knobs["edge"]
    scale = knobs["scale"]

    st = {
        "records": 0, "versions_planned": 0, "versions_dropped": 0,
        "originals_dropped": 0, "stale_forced": 0, "edge_treated": 0,
        "dup_rows": 0, "quiet_files": 0, "rows_rescheduled": 0,
        "rows_suppressed": 0,
    }

    quiet = {f: [False] * days for f in files}
    qrng = Rng(seed, 11)
    for i in range(days):
        for f in files:
            if qrng.chance(knobs["quiet_file"]):
                quiet[f][i] = True
                st["quiet_files"] += 1

    rows = {f: [[] for _ in range(days)] for f in files}
    carries_max_late = [False] * days
    id_base = mix64(seed * GOLDEN + 0x1F83D9ABFB41BD6B)
    counter = 0

    def place(f, text, event_idx, arrive_idx, rng, pinned=False):
        if quiet[f][arrive_idx]:
            q = quiet[f]
            options = [a for a in range(event_idx, min(event_idx + WINDOW, last) + 1) if not q[a]]
            if options:
                arrive_idx = options[rng.below(len(options))]
                st["rows_rescheduled"] += 1
            elif not pinned:
                st["rows_suppressed"] += 1
                return False
        rows[f][arrive_idx].append(text)
        if arrive_idx - event_idx == WINDOW:
            carries_max_late[arrive_idx] = True
        return True

    for i in range(days):
        base = feeds.base_records(world, Rng(seed, 21, i), dates[i], scale)
        max_delay = min(WINDOW, last - i)
        zone = bool(edge) and _in_edge_zone(start + i)
        event_date = dates[i]
        for fi, f in enumerate(files):
            rng = Rng(seed, 31 + fi, i)
            cols = headers[f][4:]
            moves = move_columns.get(f, cols)
            for payload in base.get(f, ()):
                counter += 1
                st["records"] += 1
                rid = "%016x" % mix64(id_base + counter * GOLDEN)
                x = rng.next()
                x, r_rev = divmod(x, 1000)
                x, r_can = divmod(x, 1000)
                x, r_dup = divmod(x, 1000)
                x, r_edge = divmod(x, 1000)
                r_late = x % late_total
                delay = 0 if r_late < late_cut[0] else 1 if r_late < late_cut[1] else 2 if r_late < late_cut[2] else 3
                if delay > max_delay:
                    delay = max_delay

                pinned = bool(payload.get("_pin"))
                treat = -1
                if zone and r_edge < 400 and not pinned:
                    treat = rng.below(4)
                    st["edge_treated"] += 1

                steps = []
                if max_versions > 1 and not pinned:
                    if r_rev < p_revise:
                        n = 1
                        while n < max_versions - 1 and rng.chance(450):
                            n += 1
                        steps = ["r"] * n
                    if r_can < p_cancel:
                        pos = rng.below(len(steps) + 1)
                        steps.insert(pos, "c")
                        if rng.chance(p_uncancel):
                            steps.insert(pos + 1 + rng.below(len(steps) - pos), "u")
                    del steps[max_versions - 1:]
                pin_last = False
                if treat == 1:
                    if "c" not in steps:
                        steps.append("c")
                    pin_last = True
                elif treat == 2:
                    steps.append("m")
                    pin_last = True
                elif treat == 3:
                    if "c" not in steps:
                        steps.append("c")
                    steps.append("u")
                    pin_last = True

                if not steps:
                    # the common case: one version
                    if treat == 0:
                        delay = max_delay
                    text = "%s,1,%s,0,%s" % (rid, event_date, ",".join([str(payload[c]) for c in cols]))
                    st["versions_planned"] += 1
                    out = place(f, text, i, i + delay, rng, pinned)
                    if r_dup < p_dup:
                        again = delay
                        while True:
                            again = again + rng.below(max_delay - again + 1)
                            if place(f, text, i, i + again, rng, pinned):
                                out = True
                            st["dup_rows"] += 1
                            if not rng.chance(250):
                                break
                    if observe is not None:
                        observe(world, f, event_date, dict(payload, _id=rid) if out else None)
                    continue

                # several versions
                vnum = 1
                if rng.chance(60):
                    vnum = 2 + rng.below(2)
                cur = dict(payload)
                cancelled = 0
                versions = [(vnum, 0, cur)]
                for s in steps:
                    vnum += 1
                    if rng.chance(150):
                        vnum += 1 + rng.below(3)
                    if s == "r":
                        cur = feeds.revise(world, rng, f, cur)
                    elif s == "m":
                        for _ in range(12):
                            new = feeds.revise(world, rng, f, cur)
                            if any(str(new[c]) != str(cur[c]) for c in moves):
                                break
                        cur = new
                    elif s == "c":
                        cancelled = 1
                        if rng.chance(200):
                            cur = feeds.revise(world, rng, f, cur)
                    else:
                        cancelled = 0
                        if rng.chance(300):
                            cur = feeds.revise(world, rng, f, cur)
                    versions.append((vnum, cancelled, cur))
                n = len(versions)
                st["versions_planned"] += n

                delays = [delay]
                d = delay
                for _ in range(n - 1):
                    d = min(max_delay, d + rng.weighted(_STEP_DELAY))
                    delays.append(d)
                if treat == 0:
                    delays = [max_delay] * n
                if pin_last:
                    delays[-1] = max_delay

                if rng.chance(p_stale):
                    j = rng.below(n - 1)
                    k = j + 1 + rng.below(n - 1 - j)
                    if delays[j] < delays[k]:
                        delays[j], delays[k] = delays[k], delays[j]
                    elif delays[j] == delays[k]:
                        if delays[k] > 0:
                            delays[k] = rng.below(delays[k])
                        elif max_delay > 0:
                            delays[j] = 1 + rng.below(max_delay)
                    st["stale_forced"] += 1

                dropped = ()
                if rng.chance(p_drop):
                    j = rng.below(n - 1) if rng.chance(600) else 0
                    dropped = (j,)
                    if n > 2 and rng.chance(200):
                        dropped = (j, rng.below(n - 1))

                best = None
                for idx in range(n):
                    if idx in dropped:
                        st["versions_dropped"] += 1
                        if idx == 0:
                            st["originals_dropped"] += 1
                        continue
                    vnum, cancelled, pl = versions[idx]
                    text = "%s,%d,%s,%d,%s" % (rid, vnum, event_date, cancelled,
                                               ",".join([str(pl[c]) for c in cols]))
                    out = place(f, text, i, i + delays[idx], rng)
                    hit = r_dup < p_dup if idx == 0 else rng.chance(p_dup)
                    if hit:
                        again = delays[idx]
                        while True:
                            again = again + rng.below(max_delay - again + 1)
                            if place(f, text, i, i + again, rng):
                                out = True
                            st["dup_rows"] += 1
                            if not rng.chance(250):
                                break
                    if out and (best is None or vnum > best[0]):
                        best = (vnum, cancelled, pl)
                if observe is not None:
                    observe(world, f, event_date,
                            None if best is None or best[1] else dict(best[2], _id=rid))

    rrng = Rng(seed, 51)
    deliveries = []
    for i in range(days):
        out = {}
        for fi, f in enumerate(files):
            lines = rows[f][i]
            Rng(seed, 41 + fi, i).shuffle(lines)
            head = ",".join(headers[f])
            out[f] = head + "\n" + "".join([line + "\n" for line in lines])
        repeat = 0
        if rrng.chance(knobs["repeat"]):
            repeat = 2 if rrng.chance(200) else 1
        if edge and carries_max_late[i]:
            early = datetime.date.fromordinal(start + i).day <= WINDOW + 1
            if rrng.chance(700 if early else 350) and repeat == 0:
                repeat = 1
        deliveries.append({"date": dates[i], "files": out, "repeat": repeat})

    LAST_STATS.clear()
    LAST_STATS.update(st)
    return deliveries


def _parse(text):
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def check(deliveries):
    """Independent validation of feed rules 1-5. Returns a list of problems (empty when valid)."""
    problems = []

    def bad(msg):
        if len(problems) < 50:
            problems.append(msg)

    if not deliveries:
        return ["no deliveries"]
    file_set = sorted(deliveries[0]["files"])
    headers = {}
    event_of = {}
    text_of = {}
    prev = None
    for dv in deliveries:
        day = dv["date"]
        try:
            day_ord = datetime.date.fromisoformat(day).toordinal()
        except ValueError:
            bad("delivery date %r is not a date" % day)
            continue
        if prev is not None and day_ord != prev + 1:
            bad("delivery %s does not follow the previous date" % day)
        prev = day_ord
        if not isinstance(dv.get("repeat"), int) or isinstance(dv.get("repeat"), bool) or dv["repeat"] < 0:
            bad("delivery %s: repeat must be a non-negative integer" % day)
        if sorted(dv["files"]) != file_set:
            bad("delivery %s: file set differs" % day)
        for name in sorted(dv["files"]):
            text = dv["files"][name]
            where = "%s/%s" % (day, name)
            if "\r" in text or not text.endswith("\n"):
                bad("%s: bad line endings" % where)
            lines = _parse(text)
            if not lines:
                bad("%s: header missing" % where)
                continue
            header = lines[0]
            if name not in headers:
                headers[name] = header
                if header.split(",")[:4] != ["id", "version", "event_date", "cancelled"]:
                    bad("%s: header does not start with id,version,event_date,cancelled" % where)
            elif headers[name] != header:
                bad("%s: header changed" % where)
            width = len(header.split(","))
            events = event_of.setdefault(name, {})
            texts = text_of.setdefault(name, {})
            for n, line in enumerate(lines[1:], 2):
                parts = line.split(",")
                if len(parts) != width or "" in parts:
                    bad("%s line %d: wrong number of fields" % (where, n))
                    continue
                rid, version, event, cancelled = parts[:4]
                if len(rid) != 16 or rid.strip("0123456789abcdef"):
                    bad("%s line %d: id is not 16 lowercase hex" % (where, n))
                if not version.isdigit() or version[0] == "0":
                    bad("%s line %d: version is not a positive integer" % (where, n))
                if cancelled not in ("0", "1"):
                    bad("%s line %d: cancelled is not 0 or 1" % (where, n))
                try:
                    if len(event) != 10:
                        raise ValueError(event)
                    ev_ord = datetime.date.fromisoformat(event).toordinal()
                except ValueError:
                    bad("%s line %d: event_date is not a date" % (where, n))
                    continue
                if not ev_ord <= day_ord <= ev_ord + WINDOW:
                    bad("%s line %d: event date %s outside the delivery window" % (where, n, event))
                if events.setdefault(rid, event) != event:
                    bad("%s line %d: id %s changed event_date" % (where, n, rid))
                key = (rid, version)
                if texts.setdefault(key, line) != line:
                    bad("%s line %d: id %s version %s differs from an earlier copy" % (where, n, rid, version))
    return problems


def stats(deliveries):
    """Authoring aid: counts of what a sequence really contains."""
    out = {
        "deliveries": len(deliveries), "rows": 0, "ids": 0,
        "rows_by_delay": [0] * (WINDOW + 1), "duplicate_rows": 0,
        "ids_multi_version": 0, "stale_arrivals": 0, "stale_same_file": 0,
        "same_delivery_multi_version": 0, "ids_first_seen_cancelled": 0,
        "cancel_before_original": 0, "ids_ending_cancelled": 0,
        "ids_cancelled_then_uncancelled": 0, "header_only_files": 0,
        "repeat_dates": 0, "repeat_dates_with_max_late_rows": 0,
        "month_end_rows_next_month": 0, "moved": {}, "per_file": {},
    }
    seen = {}  # (file, id) -> list of (delivery index, position, version, cancelled, payload)
    for di, dv in enumerate(deliveries):
        day = datetime.date.fromisoformat(dv["date"])
        day_ord = day.toordinal()
        has_max_late = False
        for name in dv["files"]:
            lines = _parse(dv["files"][name])
            if len(lines) <= 1:
                out["header_only_files"] += 1
            pf = out["per_file"].setdefault(name, {"rows": 0, "ids": 0, "header": lines[0].split(",")})
            for pos, line in enumerate(lines[1:]):
                parts = line.split(",")
                ev = datetime.date.fromisoformat(parts[2])
                delay = day_ord - ev.toordinal()
                out["rows"] += 1
                pf["rows"] += 1
                out["rows_by_delay"][delay] += 1
                if delay == WINDOW:
                    has_max_late = True
                if ev.month != day.month and datetime.date.fromordinal(ev.toordinal() + WINDOW).month != ev.month:
                    out["month_end_rows_next_month"] += 1
                seen.setdefault((name, parts[0]), []).append((di, pos, int(parts[1]), parts[3], parts[4:]))
        if dv["repeat"]:
            out["repeat_dates"] += 1
            if has_max_late:
                out["repeat_dates_with_max_late_rows"] += 1
    for (name, rid), items in seen.items():
        pf = out["per_file"][name]
        pf["ids"] += 1
        out["ids"] += 1
        first_seen = {}
        by_delivery = {}
        best_so_far = 0
        best_delivery = -1
        for di, pos, version, cancelled, payload in items:
            if version in first_seen:
                out["duplicate_rows"] += 1
            else:
                first_seen[version] = (di, cancelled, payload)
                if version < best_so_far:
                    if di > best_delivery:
                        out["stale_arrivals"] += 1
                    else:
                        out["stale_same_file"] += 1
            if version > best_so_far:
                best_so_far = version
                best_delivery = di
            by_delivery.setdefault(di, set()).add(version)
        versions = sorted(first_seen)
        if len(versions) > 1:
            out["ids_multi_version"] += 1
            header = pf["header"][4:]
            for ci, col in enumerate(header):
                first_value = first_seen[versions[0]][2][ci]
                if any(first_seen[v][2][ci] != first_value for v in versions):
                    key = "%s:%s" % (name, col)
                    out["moved"][key] = out["moved"].get(key, 0) + 1
        for di in by_delivery:
            if len(by_delivery[di]) > 1:
                out["same_delivery_multi_version"] += 1
        first_di = items[0][0]
        first_rows = [it for it in items if it[0] == first_di]
        if all(it[3] == "1" for it in first_rows):
            out["ids_first_seen_cancelled"] += 1
            top = max(it[2] for it in first_rows)
            if any(it[0] > first_di and it[2] < top and it[3] == "0" for it in items):
                out["cancel_before_original"] += 1
        final = first_seen[versions[-1]]
        if final[1] == "1":
            out["ids_ending_cancelled"] += 1
        elif any(first_seen[v][1] == "1" for v in versions):
            out["ids_cancelled_then_uncancelled"] += 1
    for pf in out["per_file"].values():
        del pf["header"]
    return out
