"""Discount pricing. The parameter name is part of the call contract."""


def apply_discount(total, pct):
    if not 0 <= pct <= 100:
        raise ValueError(f"pct out of range: {pct}")
    return round(total * (100 - pct) / 100, 2)
