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
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from app.core.errors import AppError
from app.core.permissions import DECISION_ROLES, PROJECT_SCOPED_ROLES, Role


class PolicyError(AppError):
    status_code = 422
    code = "approval_policy_invalid"


class NoPolicyError(AppError):
    status_code = 422
    code = "no_approval_policy"


class DecisionReasonRequiredError(AppError):
    status_code = 422
    code = "decision_reason_required"


class ReassignTargetError(AppError):
    status_code = 422
    code = "reassign_target_invalid"


# Money bounds of a policy: non-negative, finite, at most 14 integer digits (NUMERIC(18,2)
# amounts never exceed that), 2 decimals. Strings such as "abc", "NaN", "1e30" are refused.
PolicyAmount = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2, allow_inf_nan=False)]


class PolicyConditions(BaseModel):
    """Typed policy conditions (APR-01/APR-02). ``None`` means "no condition"."""

    model_config = ConfigDict(extra="forbid")

    min_amount: PolicyAmount | None = None
    max_amount: PolicyAmount | None = None  # exclusive
    non_po: StrictBool | None = None
    vendor_approved: StrictBool | None = None
    project_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)


def _error_text(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        where = ".".join(str(x) for x in err["loc"]) or "conditions"
        parts.append(f"{where}: {err['msg']}")
    return "; ".join(parts)


def parse_conditions(
    conditions: Mapping[str, Any], document_type: str | None = None
) -> dict[str, Any]:
    """Validate and normalize conditions to their stored JSON form (decimal strings, real
    booleans, UUID strings). Raises ``PolicyError`` with a readable message."""
    unknown = set(conditions) - set(PolicyConditions.model_fields)
    if unknown:
        raise PolicyError(f"Unknown condition(s): {sorted(unknown)}")
    try:
        parsed = PolicyConditions.model_validate(dict(conditions))
    except ValidationError as exc:
        raise PolicyError(f"Invalid condition: {_error_text(exc)}") from None
    lo = parsed.min_amount or Decimal("0")
    if parsed.max_amount is not None and parsed.max_amount <= lo:
        raise PolicyError("Amount range is invalid: max_amount must be above min_amount")
    if parsed.project_ids is not None and len(set(parsed.project_ids)) != len(parsed.project_ids):
        raise PolicyError("project_ids contains duplicates")
    if document_type is not None and document_type != "invoice" and parsed.non_po is not None:
        raise PolicyError("The non_po condition only applies to invoice policies")
    out: dict[str, Any] = parsed.model_dump(mode="json", exclude_none=True)
    if parsed.project_ids == []:
        out.pop("project_ids", None)
    return out


@dataclass(frozen=True)
class RequestFacts:
    amount: Decimal
    project_id: uuid.UUID | None
    non_po: bool = False
    vendor_approved: bool = True


def validate_policy(
    conditions: Mapping[str, Any],
    steps: Sequence[Mapping[str, Any]],
    document_type: str | None = None,
) -> dict[str, Any]:
    """Validate a policy; returns the normalized conditions."""
    normalized = parse_conditions(conditions, document_type)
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
        if len(set(roles)) != len(roles):
            raise PolicyError(f"Step roles contain duplicates: {roles}")
        if int(s.get("step", 0)) < 1 or int(s.get("count", 1)) < 1:
            raise PolicyError("Step numbers and counts start at 1")
    return normalized


def _amount(value: Any, default: Decimal | None) -> Decimal | None:
    if value is None:
        return default
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def _flag(value: Any) -> bool:
    """Stored flags are real booleans; tolerate legacy strings saved before APR-02."""
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return bool(value)


def unfillable_reason(
    steps: Sequence[Mapping[str, Any]], members: Sequence[tuple[uuid.UUID, str]]
) -> str | None:
    """Why the policy can never complete with these members, or None (APR-03).

    Every approval slot needs a *different* person (one decision per person per request), so
    the slots must be matched to distinct members holding one of the slot's roles. Uses a
    simple augmenting-path bipartite matching; sizes are tiny (<= 50 slots)."""
    slots: list[tuple[int, frozenset[str]]] = []
    for s in steps:
        for _ in range(int(s.get("count", 1))):
            slots.append((int(s["step"]), frozenset(s.get("any_of_roles") or [])))
    users = list(dict.fromkeys(members))
    owner_of: dict[int, int] = {}  # user index -> slot index

    def place(slot: int, seen: set[int]) -> bool:
        for u, (_uid, role) in enumerate(users):
            if role not in slots[slot][1] or u in seen:
                continue
            seen.add(u)
            if u not in owner_of or place(owner_of[u], seen):
                owner_of[u] = slot
                return True
        return False

    unfilled = [i for i in range(len(slots)) if not place(i, set())]
    if not unfilled:
        return None
    step, roles = slots[unfilled[0]]
    holders = sum(1 for _uid, role in users if role in roles)
    return (
        f"This policy needs {len(slots)} different approvers, but step {step} "
        f"({', '.join(sorted(roles))}) cannot be filled: only {holders} active member(s) hold "
        "those roles and each person can decide only once per request. Add members or change "
        "the steps."
    )


def matches(conditions: Mapping[str, Any], facts: RequestFacts) -> bool:
    lo = _amount(conditions.get("min_amount"), Decimal("0"))
    hi = _amount(conditions.get("max_amount"), None)
    if lo is None or (conditions.get("max_amount") is not None and hi is None):
        return False  # malformed legacy bound: never apply the policy to anything
    if facts.amount < lo:
        return False
    if hi is not None and facts.amount >= hi:
        return False
    if conditions.get("non_po") is not None and _flag(conditions["non_po"]) != facts.non_po:
        return False
    if (
        conditions.get("vendor_approved") is not None
        and _flag(conditions["vendor_approved"]) != facts.vendor_approved
    ):
        return False
    project_ids = conditions.get("project_ids")
    if not project_ids:
        return True
    if not isinstance(project_ids, list):
        return False  # malformed legacy value
    return facts.project_id is not None and str(facts.project_id) in {str(p) for p in project_ids}


def overlaps(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """True when some request could match both condition sets (APR-07)."""
    a_lo, b_lo = (
        _amount(a.get("min_amount"), Decimal("0")),
        _amount(b.get("min_amount"), Decimal("0")),
    )
    a_hi, b_hi = _amount(a.get("max_amount"), None), _amount(b.get("max_amount"), None)
    if a_lo is None or b_lo is None:
        return False
    if (a_hi is not None and a_hi <= b_lo) or (b_hi is not None and b_hi <= a_lo):
        return False
    for key in ("non_po", "vendor_approved"):
        if a.get(key) is not None and b.get(key) is not None and _flag(a[key]) != _flag(b[key]):
            return False
    a_p, b_p = a.get("project_ids") or [], b.get("project_ids") or []
    return not (a_p and b_p and not {str(x) for x in a_p} & {str(x) for x in b_p})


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
