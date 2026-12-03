"""Approval policy evaluation and decider eligibility (CLAUDE.md §5.6, §5.7).

Pure functions. A policy is:
  conditions: {min_amount, max_amount (exclusive), non_po, project_ids, vendor_approved}
  steps:      [{step, any_of_roles: [...], project_scoped: bool, count: n}]
Steps with the same number run in parallel and all must approve; ``count`` asks
for n distinct people in that step. Lower step numbers complete first.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.core.errors import AppError
from app.core.permissions import DECISION_ROLES, PROJECT_SCOPED_ROLES, Role


class PolicyError(AppError):
    status_code = 422
    code = "approval_policy_invalid"


class NoPolicyError(AppError):
    status_code = 422
    code = "no_approval_policy"


@dataclass(frozen=True)
class RequestFacts:
    amount: Decimal
    project_id: uuid.UUID | None
    non_po: bool = False
    vendor_approved: bool = True


def validate_policy(conditions: Mapping[str, Any], steps: Sequence[Mapping[str, Any]]) -> None:
    allowed_conditions = {"min_amount", "max_amount", "non_po", "project_ids", "vendor_approved"}
    unknown = set(conditions) - allowed_conditions
    if unknown:
        raise PolicyError(f"Unknown condition(s): {sorted(unknown)}")
    lo = Decimal(str(conditions.get("min_amount", "0")))
    hi = conditions.get("max_amount")
    if lo < 0 or (hi is not None and Decimal(str(hi)) <= lo):
        raise PolicyError("Amount range is invalid")
    if not steps:
        raise PolicyError("A policy needs at least one approval step")
    for s in steps:
        roles = s.get("any_of_roles") or []
        if not roles:
            raise PolicyError("Every step needs at least one approver role")
        bad = [r for r in roles if r not in {x.value for x in DECISION_ROLES}]
        if bad:
            # Admin, AP, auditors and site staff cannot hold approval authority.
            raise PolicyError(
                f"Role(s) {bad} cannot approve; allowed: {sorted(x.value for x in DECISION_ROLES)}"
            )
        if int(s.get("step", 0)) < 1 or int(s.get("count", 1)) < 1:
            raise PolicyError("Step numbers and counts start at 1")


def matches(conditions: Mapping[str, Any], facts: RequestFacts) -> bool:
    if facts.amount < Decimal(str(conditions.get("min_amount", "0"))):
        return False
    hi = conditions.get("max_amount")
    if hi is not None and facts.amount >= Decimal(str(hi)):
        return False
    if conditions.get("non_po") is not None and bool(conditions["non_po"]) != facts.non_po:
        return False
    if (
        conditions.get("vendor_approved") is not None
        and bool(conditions["vendor_approved"]) != facts.vendor_approved
    ):
        return False
    project_ids = conditions.get("project_ids")
    return not project_ids or (
        facts.project_id is not None and str(facts.project_id) in project_ids
    )


def demo_steps(amount_tier: str) -> list[dict[str, Any]]:
    pm = {"any_of_roles": ["project_manager", "owner"], "project_scoped": True}
    return {
        "dept": [
            {
                "step": 1,
                "any_of_roles": ["procurement_manager", "project_manager", "owner"],
                "project_scoped": True,
            }
        ],
        "pm": [{"step": 1, **pm}],
        "pm_ctrl": [
            {"step": 1, **pm},
            {"step": 2, "any_of_roles": ["finance_controller", "owner"]},
        ],
        "owner": [{"step": 1, "any_of_roles": ["owner"]}],
    }[amount_tier]


# CLAUDE.md §5.6 demo table (D-14). "Department manager" -> procurement/project manager;
# "CFO/owner" -> owner. Non-PO invoices always need the controller (separate route, §5.5).
DEFAULT_POLICIES: list[dict[str, Any]] = [
    *[
        {
            "policy_key": f"{doc}-{key}",
            "name": f"{label} {name}",
            "document_type": doc,
            "priority": prio,
            "conditions": cond,
            "steps": demo_steps(tier),
        }
        for doc, label in (("purchase_order", "PO"), ("invoice", "Invoice"))
        for key, name, prio, cond, tier in (
            ("under-1000", "below $1,000", 20, {"min_amount": "0", "max_amount": "1000"}, "dept"),
            (
                "1000-5000",
                "$1,000-$4,999.99",
                30,
                {"min_amount": "1000", "max_amount": "5000"},
                "pm",
            ),
            (
                "5000-15000",
                "$5,000-$14,999.99",
                40,
                {"min_amount": "5000", "max_amount": "15000"},
                "pm_ctrl",
            ),
            ("15000-plus", "$15,000 and above", 50, {"min_amount": "15000"}, "owner"),
        )
    ],
    {
        "policy_key": "requisition-default",
        "name": "Requisition review",
        "document_type": "requisition",
        "priority": 10,
        "conditions": {},
        "steps": [
            {
                "step": 1,
                "any_of_roles": ["project_manager", "procurement_manager", "owner"],
                "project_scoped": True,
            }
        ],
    },
    {
        "policy_key": "invoice-non-po",
        "name": "Non-PO invoice below $15,000",
        "document_type": "invoice",
        "priority": 10,
        "conditions": {"non_po": True, "max_amount": "15000"},
        "steps": [{"step": 1, "any_of_roles": ["finance_controller", "owner"]}],
    },
    {
        "policy_key": "invoice-non-po-large",
        "name": "Non-PO invoice $15,000 and above",
        "document_type": "invoice",
        "priority": 5,
        "conditions": {"non_po": True, "min_amount": "15000"},
        "steps": [
            {"step": 1, "any_of_roles": ["finance_controller"]},
            {"step": 2, "any_of_roles": ["owner"]},
        ],
    },
]


# --- Deciders --------------------------------------------------------------------------------


@dataclass(frozen=True)
class SlotView:
    id: uuid.UUID
    step_number: int
    status: str
    roles: tuple[str, ...]
    project_scoped: bool
    approver_user_id: uuid.UUID | None


@dataclass
class DecisionCheck:
    allowed: bool
    slot_id: uuid.UUID | None = None
    reason: str | None = None
    remaining: list[list[str]] = field(default_factory=list)


def current_step(slots: Sequence[SlotView]) -> int | None:
    pending = [s.step_number for s in slots if s.status == "pending"]
    return min(pending) if pending else None


def check_decider(
    *,
    slots: Sequence[SlotView],
    user_id: uuid.UUID,
    role: Role,
    has_decide_permission: bool,
    has_project_access: bool,
    excluded_user_ids: set[uuid.UUID],
    decided_user_ids: set[uuid.UUID],
) -> DecisionCheck:
    remaining = [
        sorted(s.roles) if s.approver_user_id is None else [f"user:{s.approver_user_id}"]
        for s in sorted(slots, key=lambda s: s.step_number)
        if s.status == "pending"
    ]
    step = current_step(slots)
    if step is None:
        return DecisionCheck(False, reason="No approval is pending", remaining=remaining)
    if not has_decide_permission:
        return DecisionCheck(False, reason="Your role cannot approve", remaining=remaining)
    if user_id in excluded_user_ids:
        return DecisionCheck(
            False,
            reason="You requested or edited this item, so you cannot "
            "approve it (separation of duties)",
            remaining=remaining,
        )
    if user_id in decided_user_ids:
        return DecisionCheck(
            False, reason="You have already decided on this request", remaining=remaining
        )
    candidates = [s for s in slots if s.status == "pending" and s.step_number == step]
    personal = [s for s in candidates if s.approver_user_id == user_id]
    if personal:
        return DecisionCheck(True, slot_id=personal[0].id, remaining=remaining)
    lacking_project = False
    for s in candidates:
        if s.approver_user_id is not None or role.value not in s.roles:
            continue
        if s.project_scoped and role in PROJECT_SCOPED_ROLES and not has_project_access:
            lacking_project = True
            continue
        return DecisionCheck(True, slot_id=s.id, remaining=remaining)
    if lacking_project:
        reason = "You are not assigned to this project"
    elif any(s.approver_user_id is not None for s in candidates):
        reason = "This step is assigned to another approver"
    else:
        reason = f"Your role ({role.value}) cannot approve this step"
    return DecisionCheck(False, reason=reason, remaining=remaining)
