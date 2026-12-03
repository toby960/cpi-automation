from __future__ import annotations

import uuid
from decimal import Decimal as D

import pytest

from app.modules.purchase_orders import rules
from app.modules.purchase_orders.models import POStatus as S
from app.modules.receiving.rules import (
    LineOutcome,
    ReceivingRuleError,
    check_over_receipt,
    po_receipt_state,
    summarize,
    validate_outcome,
)

# --- State machine ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (S.DRAFT, S.SENT),
        (S.DRAFT, S.APPROVED),
        (S.PENDING_APPROVAL, S.SENT),
        (S.CLOSED, S.SENT),
        (S.CANCELLED, S.DRAFT),
        (S.SENT, S.APPROVED),
    ],
)
def test_illegal_transitions_rejected(src: S, dst: S) -> None:
    with pytest.raises(rules.InvalidTransitionError):
        rules.ensure_transition(src, dst)


def test_cannot_send_before_approval_but_can_after() -> None:
    with pytest.raises(rules.InvalidTransitionError):
        rules.ensure_transition(S.PENDING_APPROVAL, S.SENT)
    rules.ensure_transition(S.APPROVED, S.SENT)


def test_terminal_states_have_no_exits() -> None:
    assert rules.ALLOWED_TRANSITIONS[S.CLOSED] == frozenset()
    assert rules.ALLOWED_TRANSITIONS[S.CANCELLED] == frozenset()


def test_receiving_allowed_only_after_sending() -> None:
    assert not rules.can_receive(S.APPROVED, None)
    assert rules.can_receive(S.SENT, 1)
    assert rules.can_receive(S.PENDING_APPROVAL, 1)  # re-approval of a change order
    assert not rules.can_receive(S.CLOSED, 1)


# --- Receiving quantities --------------------------------------------------------------------


@pytest.mark.parametrize(
    "outcome",
    [
        LineOutcome(D("10"), D("8"), D("2"), D("1")),  # 11 > 10
        LineOutcome(D("10"), D("-1"), D("0"), D("0")),
        LineOutcome(D("0"), D("0"), D("0"), D("0")),
    ],
)
def test_invalid_line_outcomes(outcome: LineOutcome) -> None:
    with pytest.raises(ReceivingRuleError):
        validate_outcome(outcome)


def test_scenario_2_partial_deliveries_accumulate() -> None:
    receipt = summarize(
        D("100"),
        D("0"),
        [
            LineOutcome(D("40"), D("40"), D("0"), D("0")),
            LineOutcome(D("38"), D("35"), D("2"), D("1")),
        ],
    )
    assert receipt.accepted == D("75")
    assert receipt.delivered == D("78")
    assert receipt.remaining == D("25")
    assert not receipt.is_complete
    assert po_receipt_state({uuid.uuid4(): receipt}) == (True, False)


def test_over_receipt_detection_with_tolerance() -> None:
    receipt = summarize(D("100"), D("0"), [LineOutcome(D("95"), D("95"), D("0"), D("0"))])
    assert check_over_receipt(receipt, D("5"), D("0")) == 0
    assert check_over_receipt(receipt, D("6"), D("0")) == D("1")
    assert check_over_receipt(receipt, D("7"), D("2")) == 0  # 2% of 100 allowed
    assert check_over_receipt(receipt, D("8"), D("2")) == D("1")


def test_cancelled_quantity_reduces_what_is_open() -> None:
    receipt = summarize(D("100"), D("20"), [LineOutcome(D("80"), D("80"), D("0"), D("0"))])
    assert receipt.remaining == 0 and receipt.is_complete
