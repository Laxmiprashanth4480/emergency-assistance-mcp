"""Exact USD money handling (NFR-1).

Amounts are integer cents everywhere inside the system. External input is a decimal
*string*; it is parsed with `decimal.Decimal` and rejected (never rounded) if it has more
than two decimal places. Floats are never accepted.
"""

from __future__ import annotations

import re
from decimal import Decimal

from .errors import validation

CURRENCY = "USD"
MAX_AMOUNT_CENTS = 100_000_000  # $1,000,000.00 sanity cap (SPEC Q5)

# [0-9] rather than \d: \d also matches non-ASCII digits such as Arabic-Indic numerals.
AMOUNT_PATTERN = r"^[0-9]{1,7}(\.[0-9]{1,2})?$"
_AMOUNT_RE = re.compile(AMOUNT_PATTERN)


def parse_amount(value: object, field: str = "amount") -> int:
    """Parse a positive decimal string such as "300" or "300.10" into integer cents."""
    if not isinstance(value, str):
        raise validation(f"{field} must be a decimal string such as \"300.00\".", field)
    if not _AMOUNT_RE.fullmatch(value):
        raise validation(
            f"{field} must be a positive USD amount with at most 2 decimal places, e.g. \"300.00\".", field
        )
    cents = int(Decimal(value) * 100)  # exact: at most 2 fractional digits by the pattern
    if cents <= 0:
        raise validation(f"{field} must be greater than 0.00.", field)
    if cents > MAX_AMOUNT_CENTS:
        raise validation(f"{field} must not exceed {format_cents(MAX_AMOUNT_CENTS)}.", field)
    return cents


def format_cents(cents: int) -> str:
    """Format integer cents as a plain decimal string: 30010 -> "300.10"."""
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(cents), 100)
    return f"{sign}{whole}.{frac:02d}"
