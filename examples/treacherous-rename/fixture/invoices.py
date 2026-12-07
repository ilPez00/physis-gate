from pricing import apply_discount


def invoice_total(amount):
    return apply_discount(amount, pct=10)
