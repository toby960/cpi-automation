"""Unit tests for QA fixes: CSV numbers (REP-03), policy feasibility and overlap (APR-03/07)."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.core.csvutil import csv_safe, to_csv
from app.modules.approvals import rules


@pytest.mark.parametrize("value", ["-550.00", "-1", "+3", "0.00", Decimal("-550.00"), -2])
def test_csv_keeps_plain_numbers(value: object) -> None:
    assert csv_safe(value) == str(value)


@pytest.mark.parametrize(
    "value", ["-cmd|' /C calc'!A0", "=1+1", "+A1", "@SUM(A1)", "-1e5", "-1+2", "\t=x", "-"]
)
def test_csv_still_neutralises_formulas(value: str) -> None:
    assert csv_safe(value).startswith("'")


def test_to_csv_negative_column_sums() -> None:
    text = to_csv(["remaining"], [["-550.00"], ["100.00"]])
    assert text.splitlines()[1:] == ["-550.00", "100.00"]


def _members(*roles: str) -> list[tuple[uuid.UUID, str]]:
    return [(uuid.uuid4(), r) for r in roles]


def test_unfillable_same_single_person_twice() -> None:
    steps = [{"step": 1, "any_of_roles": ["owner"]}, {"step": 2, "any_of_roles": ["owner"]}]
    assert rules.unfillable_reason(steps, _members("owner", "finance_controller"))
    assert rules.unfillable_reason(steps, _members("owner", "owner")) is None


def test_unfillable_count_and_shared_roles() -> None:
    five = [{"step": 1, "any_of_roles": ["finance_controller"], "count": 5}]
    assert "cannot be filled" in (
        rules.unfillable_reason(five, _members("finance_controller")) or ""
    )
    # Matching, not greedy: step 1 (owner|controller) must leave the owner for step 2.
    steps = [
        {"step": 1, "any_of_roles": ["owner", "finance_controller"]},
        {"step": 2, "any_of_roles": ["owner"]},
    ]
    assert rules.unfillable_reason(steps, _members("owner", "finance_controller")) is None
    assert rules.unfillable_reason(rules.demo_steps("pm_ctrl"), _members("owner")) is not None


def test_overlaps() -> None:
    assert rules.overlaps({}, {"min_amount": "5"})
    assert not rules.overlaps({"max_amount": "1000"}, {"min_amount": "1000"})
    assert not rules.overlaps({"non_po": True}, {"non_po": False})
    p1, p2 = str(uuid.uuid4()), str(uuid.uuid4())
    assert not rules.overlaps({"project_ids": [p1]}, {"project_ids": [p2]})
    assert rules.overlaps({"project_ids": [p1]}, {})


def test_parse_conditions_normalizes() -> None:
    assert rules.parse_conditions({"min_amount": 10, "non_po": False}, "invoice") == {
        "min_amount": "10",
        "non_po": False,
    }
    with pytest.raises(rules.PolicyError):
        rules.parse_conditions({"min_amount": "1e30"})
