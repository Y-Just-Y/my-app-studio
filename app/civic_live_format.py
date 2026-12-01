"""Readable display of validated public figures without binary-money rounding."""

from decimal import Decimal, InvalidOperation


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def money(value):
    """Exact published USD amounts retain cents."""
    amount = _number(value)
    return f"${amount:,.2f}" if amount is not None else "Not reported"


def trillions(value):
    """A compact heading is rounded; the detailed amount remains available."""
    amount = _number(value)
    return (
        f"${amount / Decimal('1000000000000'):,.2f} trillion"
        if amount is not None
        else "Not reported"
    )


def number(value):
    """Counts are integral; model measurements retain at most one decimal place."""
    value = _number(value)
    if value is None:
        return "Not reported"
    if value == value.to_integral_value():
        return f"{value:,.0f}"
    return f"{value:,.1f}"


def percent(value):
    """Percentages are already in percent units, not fractions to multiply."""
    value = _number(value)
    return f"{value:,.1f}%" if value is not None else "Not reported"
