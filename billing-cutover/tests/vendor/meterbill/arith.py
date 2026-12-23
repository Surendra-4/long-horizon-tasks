"""Integer arithmetic shared by the billing modules."""


def scale(amount, num, den, mode):
    quotient, rest = divmod(amount * num, den)
    if rest == 0 or mode == 0:
        return quotient
    if mode == 1:
        return quotient + 1
    twice = 2 * rest
    if twice > den or (twice == den and (mode == 2 or quotient % 2 == 1)):
        return quotient + 1
    return quotient
