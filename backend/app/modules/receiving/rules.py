"""Receiving quantity rules (CLAUDE.md §4.6, §5.4). Pure functions on Decimals."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from app.core.errors import AppError

ZERO = Decimal("0")


class ReceivingRuleError(AppError):
    status_code = 422
    code = "receiving_rule_violation"


@dataclass(frozen=True)
class LineOutcome:
    delivered: Decimal
    accepted: Decimal
    damaged: Decimal
    rejected: Decimal


def validate_outcome(o: LineOutcome) -> None:
    for name, value in (
        ("delivered", o.delivered),
        ("accepted", o.accepted),
        ("damaged", o.damaged),
        ("rejected", o.rejected),
    ):
        if value < 0:
            raise ReceivingRuleError(f"Quantity {name} cannot be negative")
    if o.accepted + o.damaged + o.rejected > o.delivered:
        raise ReceivingRuleError(
            "Accepted + damaged + rejected cannot exceed the delivered quantity"
        )
    if o.delivered == 0:
        raise ReceivingRuleError("Delivered quantity must be greater than zero")


@dataclass(frozen=True)
class LineReceipt:
    """Cumulative receiving for one PO line, from counted (non-reversed) deliveries."""

    ordered: Decimal
    cancelled: Decimal
    delivered: Decimal
    accepted: Decimal
    damaged: Decimal
    rejected: Decimal

    @property
    def open_quantity(self) -> Decimal:
        return self.ordered - self.cancelled

    @property
    def remaining(self) -> Decimal:
        return max(ZERO, self.open_quantity - self.accepted)

    @property
    def over_received(self) -> Decimal:
        return max(ZERO, self.accepted - self.open_quantity)

    @property
    def is_complete(self) -> bool:
        return self.accepted >= self.open_quantity


def summarize(ordered: Decimal, cancelled: Decimal, outcomes: Iterable[LineOutcome]) -> LineReceipt:
    delivered = accepted = damaged = rejected = ZERO
    for o in outcomes:
        delivered += o.delivered
        accepted += o.accepted
        damaged += o.damaged
        rejected += o.rejected
    return LineReceipt(ordered, cancelled, delivered, accepted, damaged, rejected)


def over_receipt_allowance(open_quantity: Decimal, tolerance_pct: Decimal) -> Decimal:
    return open_quantity * tolerance_pct / Decimal("100")


def check_over_receipt(
    receipt: LineReceipt, new_accepted: Decimal, tolerance_pct: Decimal
) -> Decimal:
    """Return the quantity by which this receipt would exceed ordered + tolerance (0 if OK)."""
    limit = receipt.open_quantity + over_receipt_allowance(receipt.open_quantity, tolerance_pct)
    excess = receipt.accepted + new_accepted - limit
    return max(ZERO, excess)


def po_receipt_state(receipts: dict[uuid.UUID, LineReceipt]) -> tuple[bool, bool]:
    """(any_received, all_received) across a PO's lines."""
    any_received = any(r.accepted > 0 for r in receipts.values())
    all_received = bool(receipts) and all(r.is_complete for r in receipts.values())
    return any_received, all_received
