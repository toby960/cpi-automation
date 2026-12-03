from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from app.core.money import (
    AmountField,
    CurrencyField,
    CurrencyMismatchError,
    MoneyError,
    UnitDecimalField,
    line_total,
    quantize_amount,
    require_same_currency,
    to_decimal,
)


@pytest.mark.parametrize("bad", [1.1, 0.0, True, False, None, [1]])
def test_to_decimal_rejects_floats_bools_and_other_types(bad: object) -> None:
    with pytest.raises(MoneyError):
        to_decimal(bad)


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-inf", "abc", ""])
def test_to_decimal_rejects_non_finite_and_garbage(bad: str) -> None:
    with pytest.raises(MoneyError):
        to_decimal(bad)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("0.005", "0.01"), ("0.004", "0.00"), ("2.675", "2.68"), ("-2.675", "-2.68"), ("0", "0.00")],
)
def test_amounts_round_half_up(raw: str, expected: str) -> None:
    assert quantize_amount(Decimal(raw)) == Decimal(expected)


def test_line_total_is_rounded_once_at_line_level() -> None:
    # 3 x 33.3333 = 99.9999 -> 100.00
    assert line_total(Decimal("3"), Decimal("33.3333")) == Decimal("100.00")
    assert line_total(Decimal("100"), Decimal("120.00")) == Decimal("12000.00")
    assert line_total(Decimal("0"), Decimal("120.00")) == Decimal("0.00")


def test_currency_mismatch_is_an_error() -> None:
    assert require_same_currency("USD", "USD") == "USD"
    with pytest.raises(CurrencyMismatchError):
        require_same_currency("USD", "CAD")


class Line(BaseModel):
    amount: AmountField
    unit_price: UnitDecimalField
    currency: CurrencyField


def test_pydantic_fields_accept_strings_and_serialize_as_strings() -> None:
    line = Line.model_validate({"amount": "12000", "unit_price": "120.12345", "currency": "usd"})
    assert line.amount == Decimal("12000.00")
    assert line.unit_price == Decimal("120.1235")
    assert line.model_dump(mode="json") == {
        "amount": "12000.00",
        "unit_price": "120.1235",
        "currency": "USD",
    }


def test_pydantic_fields_reject_json_floats() -> None:
    with pytest.raises(ValidationError):
        Line.model_validate_json('{"amount": 12.5, "unit_price": "1", "currency": "USD"}')
    with pytest.raises(ValidationError):
        Line.model_validate({"amount": "1", "unit_price": "1", "currency": "US"})


def test_stored_json_keeps_decimals_exact() -> None:
    from app.core.money import to_json_safe

    assert to_json_safe({"a": Decimal("12000.10"), "b": [Decimal("0.0001")]}) == {
        "a": "12000.10",
        "b": ["0.0001"],
    }
