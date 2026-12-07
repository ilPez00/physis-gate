from pricing import apply_discount


def checkout_total(prices, pct=0):
    return apply_discount(sum(prices), pct=pct)
