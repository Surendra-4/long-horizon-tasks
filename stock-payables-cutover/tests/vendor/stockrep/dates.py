"""Date arithmetic. Dates are YYYY-MM-DD text, which sorts in calendar order."""
import datetime
import re

_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_date(text):
    return bool(_SHAPE.match(text))


def to_ordinal(text):
    return datetime.date(int(text[0:4]), int(text[5:7]), int(text[8:10])).toordinal()


def from_ordinal(number):
    return datetime.date.fromordinal(number).isoformat()


def add_days(text, count):
    return from_ordinal(to_ordinal(text) + count)


def weekday(text):
    """Monday is 0, Sunday is 6."""
    return datetime.date.fromordinal(to_ordinal(text)).weekday()


def day_range(start, end):
    return [from_ordinal(number) for number in range(to_ordinal(start), to_ordinal(end) + 1)]


def days_ending(end, count):
    return day_range(add_days(end, 1 - count), end)


def month_of(text):
    return text[:7]


def month_day(text):
    return int(text[5:7]) * 100 + int(text[8:10])


def shift_month(month, count):
    index = int(month[:4]) * 12 + int(month[5:7]) - 1 + count
    return "%04d-%02d" % (index // 12, index % 12 + 1)


def month_of_ordinal(number):
    return from_ordinal(number)[:7]


def month_first(month):
    return to_ordinal(month + "-01")


def month_last(month):
    return month_first(shift_month(month, 1)) - 1
