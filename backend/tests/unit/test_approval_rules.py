from __future__ import annotations

import uuid
from decimal import Decimal as D
from typing import Any

import pytest

from app.core.permissions import Role
from app.modules.approvals import rules
from app.modules.approvals.rules import RequestFacts, SlotView, check_decider


def policy_for(doc: str, amount: str, non_po: bool = False) -> dict[str, Any]:
    candidates = sorted(
        (p for p in rules.DEFAULT_POLICIES if p["document_type"] == doc),
        key=lambda p: p["priority"],
    )
    facts = RequestFacts(D(amount), None, non_po=non_po)
    return next(p for p in candidates if rules.matches(p["conditions"], facts))


@pytest.mark.parametrize(
    ("amount", "key"),
    [
        ("999.99", "under-1000"),
        ("1000", "1000-5000"),
        ("4999.99", "1000-5000"),
        ("5000", "5000-15000"),
        ("14999.99", "5000-15000"),
        ("15000", "15000-plus"),
    ],
)
@pytest.mark.parametrize("doc", ["purchase_order", "invoice"])
def test_demo_thresholds(doc: str, amount: str, key: str) -> None:
    assert policy_for(doc, amount)["policy_key"] == f"{doc}-{key}"


def test_non_po_invoices_use_a_separate_route() -> None:
    assert policy_for("invoice", "500", non_po=True)["policy_key"] == "invoice-non-po"
    big = policy_for("invoice", "20000", non_po=True)
    assert big["policy_key"] == "invoice-non-po-large"
    assert [s["any_of_roles"] for s in big["steps"]] == [["finance_controller"], ["owner"]]


def test_all_default_policies_are_valid() -> None:
    for p in rules.DEFAULT_POLICIES:
        rules.validate_policy(p["conditions"], p["steps"])


@pytest.mark.parametrize("role", ["admin", "auditor", "ap_specialist", "site_supervisor"])
def test_roles_without_decision_authority_cannot_be_approvers(role: str) -> None:
    with pytest.raises(rules.PolicyError, match="cannot approve"):
        rules.validate_policy({}, [{"step": 1, "any_of_roles": [role]}])


@pytest.mark.parametrize(
    ("conditions", "steps"),
    [
        ({"min_amount": "500", "max_amount": "100"}, [{"step": 1, "any_of_roles": ["owner"]}]),
        ({"colour": "red"}, [{"step": 1, "any_of_roles": ["owner"]}]),
        ({}, []),
        ({}, [{"step": 0, "any_of_roles": ["owner"]}]),
    ],
)
def test_invalid_policies_rejected(conditions: dict[str, Any], steps: list[Any]) -> None:
    with pytest.raises(rules.PolicyError):
        rules.validate_policy(conditions, steps)


def test_project_condition() -> None:
    pid = uuid.uuid4()
    assert rules.matches({"project_ids": [str(pid)]}, RequestFacts(D("1"), pid))
    assert not rules.matches({"project_ids": [str(pid)]}, RequestFacts(D("1"), uuid.uuid4()))


# --- Deciders -----------------------------------------------------------------------------------

U = [uuid.uuid4() for _ in range(5)]


def slots(*specs: tuple[int, list[str], bool, uuid.UUID | None, str]) -> list[SlotView]:
    return [
        SlotView(uuid.uuid4(), n, status, tuple(roles), scoped, user)
        for n, roles, scoped, user, status in specs
    ]


TWO = slots(
    (1, ["project_manager", "owner"], True, None, "pending"),
    (2, ["finance_controller", "owner"], False, None, "pending"),
)


def decide(
    role: Role,
    user: uuid.UUID,
    s: list[SlotView] = TWO,
    *,
    perm: bool = True,
    access: bool = True,
    excluded: set[uuid.UUID] | None = None,
    decided: set[uuid.UUID] | None = None,
) -> rules.DecisionCheck:
    return check_decider(
        slots=s,
        user_id=user,
        role=role,
        has_decide_permission=perm,
        has_project_access=access,
        excluded_user_ids=excluded or set(),
        decided_user_ids=decided or set(),
    )


def test_sequential_steps_only_current_step_can_act() -> None:
    assert decide(Role.PROJECT_MANAGER, U[0]).allowed
    early = decide(Role.FINANCE_CONTROLLER, U[1])
    assert not early.allowed and "cannot approve this step" in (early.reason or "")


def test_scenario_7_and_admin() -> None:
    assert not decide(Role.SITE_SUPERVISOR, U[0], perm=False).allowed
    assert not decide(Role.ADMIN, U[0], perm=False).allowed


def test_separation_of_duties() -> None:
    excluded = decide(Role.OWNER, U[0], excluded={U[0]})
    assert not excluded.allowed and "separation of duties" in (excluded.reason or "")
    twice = decide(Role.OWNER, U[0], decided={U[0]})
    assert not twice.allowed and "already decided" in (twice.reason or "")


def test_project_scoped_step() -> None:
    no_access = decide(Role.PROJECT_MANAGER, U[0], access=False)
    assert not no_access.allowed and "not assigned" in (no_access.reason or "")
    assert decide(Role.OWNER, U[0], access=False).allowed  # owner is not project-scoped


def test_parallel_step_and_personal_assignment() -> None:
    parallel = slots(
        (1, ["project_manager"], False, None, "pending"),
        (1, ["finance_controller"], False, None, "pending"),
    )
    assert decide(Role.FINANCE_CONTROLLER, U[1], parallel).allowed  # same step, any order
    delegated = slots((1, ["project_manager"], False, U[2], "pending"))
    assert decide(Role.PROJECT_MANAGER, U[2], delegated).allowed
    other = decide(Role.PROJECT_MANAGER, U[3], delegated)
    assert not other.allowed and "another approver" in (other.reason or "")


def test_nothing_pending() -> None:
    done = slots((1, ["owner"], False, None, "approved"))
    assert decide(Role.OWNER, U[0], done).reason == "No approval is pending"
