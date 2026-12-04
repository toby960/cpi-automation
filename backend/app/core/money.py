"""Decimal-only money and quantity helpers (D-09).

Amounts are stored as NUMERIC(18,2); unit prices and quantities as NUMERIC(18,4).
Floats are rejected everywhere: binary floating point cannot represent most
decimal cents exactly.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BeforeValidator, PlainSerializer

AMOUNT_PLACES = Decimal("0.01")
UNIT_PLACES = Decimal("0.0001")
# Largest magnitudes the columns can hold: NUMERIC(18,2) and NUMERIC(18,4). Values at or
# above these are refused as validation errors instead of failing in the database.
AMOUNT_LIMIT = Decimal(10) ** 16
UNIT_LIMIT = Decimal(10) ** 14
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


class MoneyError(ValueError):
    pass


class CurrencyMismatchError(MoneyError):
    pass


def to_decimal(value: object) -> Decimal:
    """Convert str/int/Decimal to a finite Decimal. Floats and bools are rejected."""
    if isinstance(value, bool | float):
        raise MoneyError("Monetary and quantity values must be decimal strings, not floats")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int | str):
        try:
            result = Decimal(str(value).strip())
        except InvalidOperation as exc:
            raise MoneyError(f"Invalid decimal value: {value!r}") from exc
    else:
        raise MoneyError(f"Unsupported decimal type: {type(value).__name__}")
    if not result.is_finite():
        raise MoneyError("Decimal value must be finite")
    return result


def quantize_amount(value: Decimal) -> Decimal:
    return value.quantize(AMOUNT_PLACES, rounding=ROUND_HALF_UP)


def quantize_unit(value: Decimal) -> Decimal:
    return value.quantize(UNIT_PLACES, rounding=ROUND_HALF_UP)


def line_total(quantity: Decimal, unit_price: Decimal) -> Decimal:
    """Line total rounded once, at line level (D-09)."""
    return quantize_amount(quantity * unit_price)


def validate_currency(code: str) -> str:
    if not _CURRENCY_RE.match(code):
        raise MoneyError("Currency must be a 3-letter ISO 4217 code")
    return code


def require_same_currency(*codes: str) -> str:
    unique = set(codes)
    if len(unique) != 1:
        raise CurrencyMismatchError(f"Currency mismatch: {sorted(unique)}")
    return codes[0]


def _bounded(value: object, limit: Decimal) -> Decimal:
    result = to_decimal(value)
    # Check before quantizing: quantize() itself fails on very large exponents ("1e40").
    if abs(result) >= limit:
        raise MoneyError(f"Value is too large (must be less than {limit:,.0f} in magnitude)")
    return result


def _validate_amount(value: object) -> Decimal:
    result = quantize_amount(_bounded(value, AMOUNT_LIMIT))
    if abs(result) >= AMOUNT_LIMIT:  # rounding up to the limit
        raise MoneyError("Value is too large")
    return result


def _validate_unit(value: object) -> Decimal:
    result = quantize_unit(_bounded(value, UNIT_LIMIT))
    if abs(result) >= UNIT_LIMIT:
        raise MoneyError("Value is too large")
    return result


def _serialize(value: Decimal) -> str:
    return format(value, "f")


def to_json_safe(obj: Any) -> Any:
    """JSON-encode for storage (audit rows, snapshots) keeping Decimals exact.

    FastAPI's default jsonable_encoder turns Decimal into float, which would
    silently put binary floating point into stored financial history.
    """
    from fastapi.encoders import jsonable_encoder

    return jsonable_encoder(obj, custom_encoder={Decimal: _serialize})


# Pydantic field types: accept decimal strings/ints, reject floats, serialize as strings.
AmountField = Annotated[
    Decimal,
    BeforeValidator(_validate_amount),
    PlainSerializer(_serialize, return_type=str, when_used="json"),
]
UnitDecimalField = Annotated[
    Decimal,
    BeforeValidator(_validate_unit),
    PlainSerializer(_serialize, return_type=str, when_used="json"),
]
CurrencyField = Annotated[str, BeforeValidator(lambda v: validate_currency(str(v).upper()))]


def to_json_dict(obj: Any) -> dict[str, Any]:
    """``to_json_safe`` for mappings, typed as a dict (for API payload builders)."""
    result: dict[str, Any] = to_json_safe(obj)
    return result
