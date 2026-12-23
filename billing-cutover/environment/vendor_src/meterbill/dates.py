"""Calendar helpers. Days are proleptic ordinals, months are YYYY-MM strings."""
import calendar
import datetime

_ordinals = {}
_months = {}


def ordinal(text):
    value = _ordinals.get(text)
    if value is None:
        value = _ordinals[text] = datetime.date.fromisoformat(text).toordinal()
    return value


def day_number(year, month, day):
    return datetime.date(year, month, day).toordinal()


def iso(day):
    return datetime.date.fromordinal(day).isoformat()


def is_date(text):
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return len(text) == 10


def month_of(day):
    value = _months.get(day)
    if value is None:
        value = _months[day] = datetime.date.fromordinal(day).isoformat()[:7]
    return value


def month_start(month):
    return ordinal(month + "-01")


def month_days(month):
    return calendar.monthrange(int(month[:4]), int(month[5:7]))[1]


def month_end(month):
    return month_start(month) + month_days(month) - 1


def shift_month(month, count):
    index = int(month[:4]) * 12 + int(month[5:7]) - 1 + count
    return "%04d-%02d" % (index // 12, index % 12 + 1)
