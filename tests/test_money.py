"""NFR-1 exact money; AC-13 amount validation."""

import pytest

from emergency_assistance.errors import DomainError, ErrorCode
from emergency_assistance.money import format_cents, parse_amount


@pytest.mark.parametrize(
    ("text", "cents"),
    [("300", 30000), ("300.1", 30010), ("300.10", 30010), ("0.01", 1), ("0.10", 10), ("1000000.00", 100_000_000), ("007.5", 750),
     ("19.99", 1999), ("0.29", 29), ("4.35", 435)],  # float(x)*100 truncates these (1998, 28, 434)
)
def test_parse_valid_amounts_exactly(text, cents):
    assert parse_amount(text) == cents


@pytest.mark.parametrize(
    "value",
    [
        "0", "0.00", "-5", "-0.01", "1.005", "abc", "", " 300", "300 ", "1e3", "1,000.00", ".50", "5.",
        "1000000.01", "99999999", "\u0663\u0660\u0660",  # Arabic-Indic digits: \d would accept these
        300, 300.0, 0.1, None, True,  # non-strings: never accept floats or numbers
    ],
)
def test_parse_rejects_invalid_amounts(value):
    with pytest.raises(DomainError) as info:
        parse_amount(value)
    assert info.value.code == ErrorCode.VALIDATION_ERROR
    assert info.value.details["field"] == "amount"


@pytest.mark.parametrize(("cents", "text"), [(0, "0.00"), (1, "0.01"), (30010, "300.10"), (100_000_000, "1000000.00"), (-150, "-1.50")])
def test_format_cents(cents, text):
    assert format_cents(cents) == text


def test_round_trip_has_no_float_drift():
    # 0.1 + 0.2 != 0.3 in floats; in cents it is exact.
    assert parse_amount("0.10") + parse_amount("0.20") == parse_amount("0.30")
    assert sum(parse_amount("0.01") for _ in range(10_000)) == parse_amount("100.00")
