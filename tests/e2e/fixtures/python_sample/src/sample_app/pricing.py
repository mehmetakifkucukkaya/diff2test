"""Pricing helpers for the sample app."""


def apply_discount(price: float, percent: float) -> float:
    """Apply a percentage discount to ``price``."""
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")
    return round(price * (1 - percent / 100), 2)
