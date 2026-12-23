"""Usage volume and account activity over the last two weeks."""
REPORT_DAYS = 14
LAPSE_DAYS = 21


def daily_usage(usage, as_of):
    first = as_of - REPORT_DAYS + 1
    units = {}
    events = {}
    accounts = {}
    for record in usage:
        if record.day < first or record.day > as_of:
            continue
        key = (record.day, record.meter)
        units[key] = units.get(key, 0) + record.units
        events[key] = events.get(key, 0) + 1
        accounts.setdefault(key, set()).add(record.account_id)
    return [(key[0], key[1], units[key], events[key], len(accounts[key]))
            for key in sorted(units)]


def account_activity(usage, as_of):
    seen = {}
    for record in usage:
        seen.setdefault(record.account_id, set()).add(record.day)
    days = list(range(as_of - REPORT_DAYS + 1, as_of + 1))
    counts = {day: [0, 0, 0, 0] for day in days}
    for used in seen.values():
        history = sorted(used)
        index = 0
        for day in days:
            while index < len(history) and history[index] <= day:
                index += 1
            if index == 0:
                continue
            row = counts[day]
            latest = history[index - 1]
            if latest == day:
                row[0] += 1
                if index == 1:
                    row[1] += 1
                elif day - history[index - 2] >= LAPSE_DAYS:
                    row[2] += 1
            elif day - latest == LAPSE_DAYS:
                row[3] += 1
    return [(day,) + tuple(counts[day]) for day in days]
