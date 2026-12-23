"""Integer arithmetic. Amounts are never negative here."""


def scale(amount, num, den, mode):
    """amount * num / den as an integer; `mode` settles the remainder."""
    return (amount * num + (0, den - 1, den // 2)[mode]) // den
