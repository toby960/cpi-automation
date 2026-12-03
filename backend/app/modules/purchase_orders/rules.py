"""Explicit, tested purchase-order state rules (CLAUDE.md §5.2).

Approval routing lives in app.modules.approvals (Phase 6).

Pure functions only: no database, no HTTP. Services call these and persist results.
"""

from __future__ import annotations

from app.core.errors import AppError
from app.modules.purchase_orders.models import POStatus

S = POStatus


class InvalidTransitionError(AppError):
    status_code = 409
    code = "invalid_state_transition"


# --- State machine --------------------------------------------------------------------------

ALLOWED_TRANSITIONS: dict[POStatus, frozenset[POStatus]] = {
    S.DRAFT: frozenset({S.PENDING_APPROVAL, S.CANCELLED}),
    S.PENDING_APPROVAL: frozenset({S.APPROVED, S.DRAFT, S.CANCELLED}),  # DRAFT = rejected
    S.APPROVED: frozenset({S.SENT, S.PENDING_APPROVAL, S.CANCELLED}),
    S.SENT: frozenset(
        {
            S.ACKNOWLEDGED,
            S.PARTIALLY_RECEIVED,
            S.FULLY_RECEIVED,
            S.PENDING_APPROVAL,
            S.CANCELLED,
            S.CLOSED,
        }
    ),
    S.ACKNOWLEDGED: frozenset(
        {S.PARTIALLY_RECEIVED, S.FULLY_RECEIVED, S.PENDING_APPROVAL, S.CANCELLED, S.CLOSED}
    ),
    S.PARTIALLY_RECEIVED: frozenset(
        {S.FULLY_RECEIVED, S.SENT, S.ACKNOWLEDGED, S.PENDING_APPROVAL, S.CLOSED}
    ),
    # Back to SENT/ACKNOWLEDGED/PARTIALLY only when a delivery is reversed.
    S.FULLY_RECEIVED: frozenset(
        {S.PARTIALLY_RECEIVED, S.SENT, S.ACKNOWLEDGED, S.PENDING_APPROVAL, S.CLOSED}
    ),
    S.CLOSED: frozenset(),
    S.CANCELLED: frozenset(),
}

# A controlled change (revision) is possible once approved, until closed/cancelled.
REVISABLE = frozenset({S.APPROVED, S.SENT, S.ACKNOWLEDGED, S.PARTIALLY_RECEIVED, S.FULLY_RECEIVED})


def ensure_transition(current: POStatus, target: POStatus) -> None:
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransitionError(
            f"A purchase order cannot move from {current.value} to {target.value}",
            details={"from": current.value, "to": target.value},
        )


def can_receive(status: POStatus, sent_revision: int | None) -> bool:
    """Goods can be received once the PO has been sent (even while a later
    revision is being re-approved), until it is closed or cancelled."""
    return sent_revision is not None and status not in (S.CLOSED, S.CANCELLED, S.DRAFT)


def receiving_status(base: POStatus, any_received: bool, all_received: bool) -> POStatus:
    """Status implied by receipts. `base` is the status to fall back to when
    nothing (or no longer anything, after a reversal) is received."""
    if all_received:
        return S.FULLY_RECEIVED
    if any_received:
        return S.PARTIALLY_RECEIVED
    return base
