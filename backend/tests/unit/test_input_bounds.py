"""Bounded money/quantity field types (QA PROC-04, INV-11, SEC-09)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from app.core.money import AmountField, UnitDecimalField


class Model(BaseModel):
    amount: AmountField | None = None
    unit: UnitDecimalField | None = None


@pytest.mark.parametrize(
    "value", ["10000000000000000", "-10000000000000000", "1e40", "9999999999999999.995"]
)
def test_amount_beyond_numeric_18_2_is_refused(value: str) -> None:
    with pytest.raises(ValidationError, match="too large"):
        Model(amount=value)


@pytest.mark.parametrize("value", ["100000000000000", "1e30", "99999999999999.99995"])
def test_unit_beyond_numeric_18_4_is_refused(value: str) -> None:
    with pytest.raises(ValidationError, match="too large"):
        Model(unit=value)


def test_largest_storable_values_are_accepted() -> None:
    m = Model(amount="9999999999999999.99", unit="99999999999999.9999")
    assert m.amount == Decimal("9999999999999999.99")
    assert m.unit == Decimal("99999999999999.9999")
