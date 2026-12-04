"""Generic approval workflow for purchase orders and invoices.

Entity modules register what happens on final approval / rejection
(``register_handlers``); this module never imports them, avoiding cycles.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.core.money import to_json_safe
from app.core.permissions import (
    PROJECT_SCOPED_ROLES,
    ROLE_PERMISSIONS,
    Permission,
    Role,
)
from app.core.tenancy import OrgContext
from app.modules.approvals import rules
from app.modules.approvals.models import (
    ApprovalEntity,
    ApprovalPolicy,
    ApprovalRequest,
    ApprovalStep,
    RequestStatus,
    StepStatus,
)
from app.modules.audit.models import ActorType
from app.modules.audit.service import record_audit
from app.modules.exceptions import service as exceptions
from app.modules.invoices.models import Invoice
from app.modules.notifications import service as notifications
from app.modules.notifications.models import Notification
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
)
from app.modules.projects.access import accessible_project_ids
from app.modules.purchase_orders.models import PurchaseOrder
from app.modules.requisitions.models import Requisition
from app.modules.users.models import User, UserStatus

Handler = Callable[[Session, OrgContext, ApprovalRequest, str | None], None]
_HANDLERS: dict[str, tuple[Handler, Handler]] = {}
LINKS = {
    "purchase_order": "/purchase-orders/{id}",
    "invoice": "/invoices/{id}",
    "requisition": "/requisitions/{id}",
}


def register_handlers(
    entity_type: ApprovalEntity, on_approved: Handler, on_rejected: Handler
) -> None:
    _HANDLERS[entity_type.value] = (on_approved, on_rejected)


def _now() -> datetime:
    return datetime.now(UTC)


# --- Policies ---------------------------------------------------------------------------------


def ensure_default_policies(db: Session, organization_id: uuid.UUID) -> None:
    """Add any default policy whose key the organization does not have yet (in any
    version or state), so new document types get a policy without overriding edits."""
    existing = set(
        db.scalars(
            select(ApprovalPolicy.policy_key).where(
                ApprovalPolicy.organization_id == organization_id
            )
        )
    )
    for p in rules.DEFAULT_POLICIES:
        if p["policy_key"] in existing:
            continue
        db.add(
            ApprovalPolicy(
                organization_id=organization_id,
                policy_key=p["policy_key"],
                name=p["name"],
                document_type=ApprovalEntity(p["document_type"]),
                priority=p["priority"],
                conditions_json=p["conditions"],
                steps_json=p["steps"],
                version=1,
                active=True,
            )
        )
    db.flush()


def select_policy(
    db: Session, organization_id: uuid.UUID, entity_type: ApprovalEntity, facts: rules.RequestFacts
) -> ApprovalPolicy:
    ensure_default_policies(db, organization_id)
    for policy in db.scalars(
        select(ApprovalPolicy)
        .where(
            ApprovalPolicy.organization_id == organization_id,
            ApprovalPolicy.document_type == entity_type,
            ApprovalPolicy.active.is_(True),
        )
        # Ties on priority go to the oldest policy (deterministic; APR-07). Saving two
        # overlapping policies with the same priority is refused in the policy API.
        .order_by(ApprovalPolicy.priority, ApprovalPolicy.created_at, ApprovalPolicy.policy_key)
    ):
        if rules.matches(policy.conditions_json, facts):
            return policy
    raise rules.NoPolicyError(
        f"No active approval policy applies to this {entity_type.value.replace('_', ' ')} "
        f"(amount {facts.amount:,.2f}). An administrator must configure one."
    )


def approver_members(db: Session, organization_id: uuid.UUID) -> list[tuple[uuid.UUID, str]]:
    """Active members (active users) whose role holds approval authority."""
    rows = db.execute(
        select(OrganizationMembership.user_id, OrganizationMembership.role)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
            User.status == UserStatus.ACTIVE,
        )
    ).all()
    return [
        (uid, Role(role).value)
        for uid, role in rows
        if Permission.APPROVALS_DECIDE in ROLE_PERMISSIONS[Role(role)]
    ]


# --- Requests ---------------------------------------------------------------------------------


def active_request(
    db: Session, organization_id: uuid.UUID, entity_type: ApprovalEntity, entity_id: uuid.UUID
) -> ApprovalRequest | None:
    return db.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.organization_id == organization_id,
            ApprovalRequest.entity_type == entity_type,
            ApprovalRequest.entity_id == entity_id,
            ApprovalRequest.status == RequestStatus.PENDING,
        )
    ).one_or_none()


def requests_for(
    db: Session, organization_id: uuid.UUID, entity_type: ApprovalEntity, entity_id: uuid.UUID
) -> list[ApprovalRequest]:
    return list(
        db.scalars(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == organization_id,
                ApprovalRequest.entity_type == entity_type,
                ApprovalRequest.entity_id == entity_id,
            )
            .order_by(ApprovalRequest.created_at)
        )
    )


def slots_of(db: Session, request: ApprovalRequest) -> list[ApprovalStep]:
    return list(
        db.scalars(
            select(ApprovalStep)
            .where(ApprovalStep.approval_request_id == request.id)
            .order_by(ApprovalStep.step_number, ApprovalStep.slot, ApprovalStep.created_at)
        )
    )


def open_request(
    db: Session,
    *,
    organization_id: uuid.UUID,
    actor: OrgContext | None,
    entity_type: ApprovalEntity,
    entity_id: uuid.UUID,
    entity_revision: int,
    amount: Decimal,
    currency: str,
    project_id: uuid.UUID | None,
    requested_by: uuid.UUID | None,
    excluded_user_ids: set[uuid.UUID],
    non_po: bool = False,
    vendor_approved: bool = True,
) -> ApprovalRequest:
    cancel_active(
        db, actor, organization_id, entity_type, entity_id, "Superseded by a new approval request"
    )
    org_currency = db.scalar(
        select(Organization.default_currency).where(Organization.id == organization_id)
    )
    if org_currency and currency.upper() != org_currency.upper():
        # Thresholds are amounts in the organization currency; there is no conversion source
        # yet (CLAUDE.md §5.5), so a foreign-currency amount cannot be routed (APR-15).
        raise rules.NoPolicyError(
            f"Approval thresholds are in {org_currency}; a {currency} amount cannot be routed "
            "until currency conversion is configured."
        )
    facts = rules.RequestFacts(
        amount=amount, project_id=project_id, non_po=non_po, vendor_approved=vendor_approved
    )
    policy = select_policy(db, organization_id, entity_type, facts)
    now = _now()
    request = ApprovalRequest(
        organization_id=organization_id,
        entity_type=entity_type,
        entity_id=entity_id,
        entity_revision=entity_revision,
        policy_id=policy.id,
        policy_version=policy.version,
        policy_snapshot_json=to_json_safe(
            {
                "policy_key": policy.policy_key,
                "name": policy.name,
                "version": policy.version,
                "conditions": policy.conditions_json,
                "steps": policy.steps_json,
                "amount": amount,
                # Kept so the request can be re-routed with the same facts later.
                "facts": {"non_po": non_po, "vendor_approved": vendor_approved},
            }
        ),
        amount=amount,
        currency=currency,
        project_id=project_id,
        requested_by_user_id=requested_by,
        excluded_user_ids_json=sorted(str(u) for u in excluded_user_ids if u),
        status=RequestStatus.PENDING,
    )
    db.add(request)
    db.flush()
    for step in policy.steps_json:
        for slot in range(int(step.get("count", 1))):
            db.add(
                ApprovalStep(
                    organization_id=organization_id,
                    approval_request_id=request.id,
                    step_number=int(step["step"]),
                    slot=slot,
                    approver_roles_json=list(step["any_of_roles"]),
                    project_scoped=bool(step.get("project_scoped", False)),
                )
            )
    db.flush()
    _activate(db, request, policy.due_hours, now)
    record_audit(
        db,
        ctx=actor,
        organization_id=organization_id,
        actor_type=ActorType.USER if actor else ActorType.SYSTEM,
        action="approval.requested",
        entity_type=entity_type.value,
        entity_id=entity_id,
        after={
            "approval_request_id": request.id,
            "policy": policy.policy_key,
            "policy_version": policy.version,
            "amount": amount,
            "steps": policy.steps_json,
        },
    )
    return request


def _activate(db: Session, request: ApprovalRequest, due_hours: int, now: datetime) -> None:
    slots = slots_of(db, request)
    step = rules.current_step([_view(s) for s in slots])
    request.current_step = step
    if step is None:
        return
    due = now + timedelta(hours=due_hours)
    for s in slots:
        if s.step_number == step and s.status is StepStatus.PENDING and s.activated_at is None:
            s.activated_at, s.due_at = now, due
    request.due_at = due
    db.flush()
    _notify_step(db, request, step)


def _view(s: ApprovalStep) -> rules.SlotView:
    return rules.SlotView(
        s.id,
        s.step_number,
        s.status.value,
        tuple(s.approver_roles_json),
        s.project_scoped,
        s.approver_user_id,
    )


def eligible_users(db: Session, request: ApprovalRequest, step: int) -> list[User]:
    """Everyone who could act on the current step (for notifications and the UI)."""
    slots = [
        s for s in slots_of(db, request) if s.step_number == step and s.status is StepStatus.PENDING
    ]
    excluded = {uuid.UUID(u) for u in request.excluded_user_ids_json}
    decided = {s.decided_by_user_id for s in slots_of(db, request) if s.decided_by_user_id}
    rows = db.execute(
        select(User, OrganizationMembership)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .where(
            OrganizationMembership.organization_id == request.organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
            User.status == UserStatus.ACTIVE,
        )
    ).all()
    out = []
    for user, membership in rows:
        role = Role(membership.role)
        if user.id in excluded or user.id in decided:
            continue
        if Permission.APPROVALS_DECIDE not in ROLE_PERMISSIONS[role]:
            continue
        access = (
            role not in PROJECT_SCOPED_ROLES
            or request.project_id is None
            or request.project_id in accessible_project_ids(db, request.organization_id, user.id)
        )
        for s in slots:
            if s.approver_user_id == user.id or (
                s.approver_user_id is None
                and role.value in s.approver_roles_json
                and (access or not s.project_scoped)
            ):
                out.append(user)
                break
    return out


def entity_label(db: Session, request: ApprovalRequest) -> str:
    """Human record label, e.g. "Purchase order PO-2026-0008" or "Invoice INV-1"."""
    org = request.organization_id
    if request.entity_type is ApprovalEntity.PURCHASE_ORDER:
        number = db.scalar(
            select(PurchaseOrder.po_number).where(
                PurchaseOrder.organization_id == org, PurchaseOrder.id == request.entity_id
            )
        )
        return f"Purchase order {number}" if number else "Purchase order"
    if request.entity_type is ApprovalEntity.REQUISITION:
        number = db.scalar(
            select(Requisition.requisition_number).where(
                Requisition.organization_id == org, Requisition.id == request.entity_id
            )
        )
        return f"Requisition {number}" if number else "Requisition"
    number = db.scalar(
        select(Invoice.invoice_number).where(
            Invoice.organization_id == org, Invoice.id == request.entity_id
        )
    )
    return f"Invoice {number}" if number else "Invoice"


def format_amount(currency: str, amount: Decimal) -> str:
    symbol = {"USD": "$", "EUR": "€", "GBP": "£", "CAD": "CA$"}.get(currency.upper())
    return f"{symbol}{amount:,.2f}" if symbol else f"{currency} {amount:,.2f}"


def _label(db: Session, request: ApprovalRequest) -> str:
    return f"{entity_label(db, request)} ({format_amount(request.currency, request.amount)})"


def _link(request: ApprovalRequest) -> str:
    return LINKS[request.entity_type.value].format(id=request.entity_id)


def _notify_step(db: Session, request: ApprovalRequest, step: int) -> None:
    users = eligible_users(db, request, step)
    notifications.notify(
        db,
        organization_id=request.organization_id,
        user_ids=[u.id for u in users],
        kind="approval_requested",
        title=f"Approval needed: {_label(db, request)}",
        body=f"Step {step} of the approval for this {request.entity_type.value.replace('_', ' ')} "
        "is waiting for you.",
        dedupe_key=f"approval:{request.id}:step:{step}",
        entity_type=request.entity_type.value,
        entity_id=request.entity_id,
        link=_link(request),
    )


@dataclass
class State:
    request: ApprovalRequest | None
    check: rules.DecisionCheck


def state_for(db: Session, ctx: OrgContext, request: ApprovalRequest | None) -> State:
    if request is None or request.status is not RequestStatus.PENDING:
        return State(request, rules.DecisionCheck(False, reason="Not awaiting approval"))
    slots = slots_of(db, request)
    access = (
        request.project_id is None
        or not ctx.is_project_scoped
        or request.project_id in ctx.project_ids
    )
    check = rules.check_decider(
        slots=[_view(s) for s in slots],
        user_id=ctx.user_id,
        role=ctx.role,
        has_decide_permission=ctx.can(Permission.APPROVALS_DECIDE),
        has_project_access=access,
        excluded_user_ids={uuid.UUID(u) for u in request.excluded_user_ids_json},
        decided_user_ids={s.decided_by_user_id for s in slots if s.decided_by_user_id},
    )
    return State(request, check)


def load_request(
    db: Session, ctx: OrgContext, request_id: uuid.UUID, *, for_update: bool = False
) -> ApprovalRequest:
    stmt = select(ApprovalRequest).where(
        ApprovalRequest.organization_id == ctx.organization_id, ApprovalRequest.id == request_id
    )
    if for_update:
        stmt = stmt.with_for_update()
    request = db.scalars(stmt).one_or_none()
    if request is None or (ctx.is_project_scoped and request.project_id not in ctx.project_ids):
        raise NotFoundError("Approval request not found")
    return request


def decide(
    db: Session, ctx: OrgContext, request: ApprovalRequest, decision: str, comment: str | None
) -> str:
    """Record one decision. Returns the request status after the decision."""
    if decision not in ("approve", "reject"):
        raise rules.PolicyError("Decision must be approve or reject")
    wanted = StepStatus.APPROVED if decision == "approve" else StepStatus.REJECTED
    if request.status is not RequestStatus.PENDING and any(
        s.decided_by_user_id == ctx.user_id and s.status is wanted for s in slots_of(db, request)
    ):
        # A retried or double-clicked identical decision that already completed the request:
        # idempotent, not a denial (APR-10). While the request is still pending a repeat is
        # refused below ("already decided"): it must not look like a second approval.
        return request.status.value
    if request.status is not RequestStatus.PENDING:
        # Not an authority refusal, so not audited as one (APR-10).
        raise PermissionDeniedError("Not awaiting approval")
    state = state_for(db, ctx, request)
    if not state.check.allowed:
        record_audit(
            db,
            ctx=ctx,
            action="approval.decision_denied",
            entity_type=request.entity_type.value,
            entity_id=request.entity_id,
            after={
                "approval_request_id": request.id,
                "reason": state.check.reason,
                "attempted": decision,
            },
        )
        db.commit()  # keep the refused attempt on record (CLAUDE.md scenario 7)
        raise PermissionDeniedError(state.check.reason or "You cannot decide on this request")
    if decision == "reject" and not (comment and comment.strip()):
        raise rules.DecisionReasonRequiredError("A reason is required to reject")
    slot = next(s for s in slots_of(db, request) if s.id == state.check.slot_id)
    now = _now()
    slot.status = StepStatus.APPROVED if decision == "approve" else StepStatus.REJECTED
    slot.decided_by_user_id, slot.decided_role = ctx.user_id, ctx.role.value
    slot.decision_comment, slot.decided_at = comment, now
    db.flush()
    record_audit(
        db,
        ctx=ctx,
        action=f"approval.{'approved' if decision == 'approve' else 'rejected'}",
        entity_type=request.entity_type.value,
        entity_id=request.entity_id,
        after={
            "approval_request_id": request.id,
            "step": slot.step_number,
            "role": ctx.role.value,
            "policy": request.policy_snapshot_json.get("policy_key"),
            "policy_version": request.policy_version,
            "amount": request.amount,
        },
        reason=comment,
    )
    on_approved, on_rejected = _HANDLERS[request.entity_type.value]
    if decision == "reject":
        for s in slots_of(db, request):
            if s.status is StepStatus.PENDING:
                s.status = StepStatus.SKIPPED
        _complete(db, request, RequestStatus.REJECTED, comment, now)
        on_rejected(db, ctx, request, comment)
        _notify_outcome(db, request, "rejected", comment)
        return request.status.value
    slots = slots_of(db, request)
    if rules.current_step([_view(s) for s in slots]) is None:
        _complete(db, request, RequestStatus.APPROVED, comment, now)
        on_approved(db, ctx, request, comment)
        _notify_outcome(db, request, "approved", comment)
    else:
        policy = db.get_one(ApprovalPolicy, request.policy_id)
        _activate(db, request, policy.due_hours, now)
    return request.status.value


def _complete(
    db: Session, request: ApprovalRequest, status: RequestStatus, reason: str | None, now: datetime
) -> None:
    request.status, request.completed_at, request.outcome_reason = status, now, reason
    request.current_step = None
    # "Approval needed" / reminder notifications are obsolete once the request is finished.
    db.execute(
        update(Notification)
        .where(
            Notification.organization_id == request.organization_id,
            Notification.entity_id == request.entity_id,
            Notification.kind.in_(["approval_requested", "approval_reminder"]),
            Notification.read_at.is_(None),
            Notification.dedupe_key.startswith(f"approval:{request.id}:")
            | Notification.dedupe_key.startswith(f"reminder:{request.id}:"),
        )
        .values(read_at=now)
        .execution_options(synchronize_session=False)
    )
    # Clear any "approval overdue" exception now that the request is finished.
    exceptions.sync_findings(
        db,
        organization_id=request.organization_id,
        entity_type="approval_request",
        entity_id=request.id,
        findings=[],
        actor_id=None,
        project_id=request.project_id,
        vendor_id=None,
    )
    db.flush()


def _notify_outcome(
    db: Session, request: ApprovalRequest, outcome: str, reason: str | None
) -> None:
    if request.requested_by_user_id is None:
        return
    notifications.notify(
        db,
        organization_id=request.organization_id,
        user_ids=[request.requested_by_user_id],
        kind=f"approval_{outcome}",
        title=f"{_label(db, request)} {outcome}",
        body=f"The approval request was {outcome}." + (f" Reason: {reason}" if reason else ""),
        dedupe_key=f"approval:{request.id}:{outcome}",
        entity_type=request.entity_type.value,
        entity_id=request.entity_id,
        link=_link(request),
    )


def cancel_active(
    db: Session,
    actor: OrgContext | None,
    organization_id: uuid.UUID,
    entity_type: ApprovalEntity,
    entity_id: uuid.UUID,
    reason: str,
) -> None:
    request = active_request(db, organization_id, entity_type, entity_id)
    if request is None:
        return
    for s in slots_of(db, request):
        if s.status is StepStatus.PENDING:
            s.status = StepStatus.SKIPPED
    _complete(db, request, RequestStatus.CANCELLED, reason, _now())
    record_audit(
        db,
        ctx=actor,
        organization_id=organization_id,
        actor_type=ActorType.USER if actor else ActorType.SYSTEM,
        action="approval.cancelled",
        entity_type=entity_type.value,
        entity_id=entity_id,
        after={"approval_request_id": request.id},
        reason=reason,
    )


def _target_problem(
    db: Session,
    request: ApprovalRequest,
    slot: ApprovalStep,
    slots: list[ApprovalStep],
    membership: OrganizationMembership,
) -> str | None:
    """Why this member cannot receive the slot, or None (APR-03, APR-09)."""
    target_user_id = membership.user_id
    if slot.approver_user_id == target_user_id:
        return "This step is already assigned to that person"
    if any(s.decided_by_user_id == target_user_id for s in slots):
        # They could never act on it: one decision per person per request.
        return "That person has already decided on this request and cannot hold another step"
    if any(s.approver_user_id == target_user_id and s.status is StepStatus.PENDING for s in slots):
        return "That person already holds another step of this request"
    target_role = Role(membership.role)
    if target_role.value not in slot.approver_roles_json:
        return (
            f"{target_role.value} cannot hold this step; it requires one of "
            f"{sorted(slot.approver_roles_json)}"
        )
    if (
        target_role in PROJECT_SCOPED_ROLES
        and request.project_id is not None
        and request.project_id
        not in accessible_project_ids(db, request.organization_id, target_user_id)
    ):
        # Delegating must not silently grant access to a project's records.
        return "That person is not assigned to this project; assign them first"
    if str(target_user_id) in request.excluded_user_ids_json:
        return "That person requested or edited this item (separation of duties)"
    target_status = db.scalar(select(User.status).where(User.id == target_user_id))
    if target_status is not UserStatus.ACTIVE:
        return "That person's account is not active"
    return None


def reassign_targets(
    db: Session, ctx: OrgContext, request: ApprovalRequest, slot_id: uuid.UUID
) -> list[User]:
    """Members a pending slot can be delegated to, for the reassign picker (APR-09)."""
    slots = slots_of(db, request)
    slot = next((s for s in slots if s.id == slot_id), None)
    if slot is None or slot.status is not StepStatus.PENDING:
        raise NotFoundError("Pending approval step not found")
    out: list[User] = []
    for user, membership in db.execute(
        select(User, OrganizationMembership)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .where(
            OrganizationMembership.organization_id == request.organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
        )
        .order_by(User.full_name)
    ).all():
        if _target_problem(db, request, slot, slots, membership) is None:
            out.append(user)
    return out


def reassign(
    db: Session,
    ctx: OrgContext,
    request: ApprovalRequest,
    slot_id: uuid.UUID,
    target_user_id: uuid.UUID,
    reason: str,
) -> ApprovalStep:
    """Delegate one pending slot to a specific person whose role fits the step."""
    slot = next((s for s in slots_of(db, request) if s.id == slot_id), None)
    if slot is None or slot.status is not StepStatus.PENDING:
        raise NotFoundError("Pending approval step not found")
    is_holder = slot.approver_user_id == ctx.user_id
    if not (
        ctx.can(Permission.APPROVALS_REASSIGN)
        or is_holder
        or state_for(db, ctx, request).check.slot_id == slot.id
    ):
        raise PermissionDeniedError("You cannot reassign this approval step")
    membership = db.scalars(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == ctx.organization_id,
            OrganizationMembership.user_id == target_user_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
        )
    ).one_or_none()
    if membership is None:
        raise NotFoundError("User not found in this organization")
    problem = _target_problem(db, request, slot, slots_of(db, request), membership)
    if problem:
        raise rules.ReassignTargetError(problem)
    is_current = slot.step_number == request.current_step
    slot.status = StepStatus.REASSIGNED
    new = ApprovalStep(
        organization_id=slot.organization_id,
        approval_request_id=request.id,
        step_number=slot.step_number,
        slot=slot.slot,
        approver_roles_json=slot.approver_roles_json,
        project_scoped=False,
        approver_user_id=target_user_id,
        # A later step's slot gets its due date when that step becomes current (APR-09).
        activated_at=_now() if slot.activated_at is not None else None,
        due_at=slot.due_at if slot.activated_at is not None else None,
        reassigned_from_step_id=slot.id,
    )
    db.add(new)
    db.flush()
    record_audit(
        db,
        ctx=ctx,
        action="approval.reassigned",
        entity_type=request.entity_type.value,
        entity_id=request.entity_id,
        after={
            "approval_request_id": request.id,
            "step": slot.step_number,
            "to_user_id": target_user_id,
        },
        reason=reason,
    )
    if not is_current:
        return new  # notified with everyone else when the step becomes current
    notifications.notify(
        db,
        organization_id=request.organization_id,
        user_ids=[target_user_id],
        kind="approval_requested",
        title=f"Approval delegated to you: {_label(db, request)}",
        body=f"Delegated by a colleague. Reason: {reason}",
        dedupe_key=f"approval:{request.id}:reassigned:{new.id}",
        entity_type=request.entity_type.value,
        entity_id=request.entity_id,
        link=_link(request),
    )
    return new


def reroute(db: Session, ctx: OrgContext, request: ApprovalRequest, reason: str) -> ApprovalRequest:
    """Way out of a stuck request (APR-03): cancel it and open a fresh request for the same
    record, routed by the policies active *now* (fix the policy first). Earlier decisions do
    not carry over; the requester/editor exclusions do. Owner/finance (reassign permission)."""
    if not ctx.can(Permission.APPROVALS_REASSIGN):
        raise PermissionDeniedError("You cannot re-route approval requests")
    if request.status is not RequestStatus.PENDING:
        raise ConflictError("Only a pending approval request can be re-routed")
    snapshot = request.policy_snapshot_json or {}
    facts = snapshot.get("facts") or {}
    legacy_non_po = (snapshot.get("conditions") or {}).get("non_po")
    non_po = bool(facts.get("non_po", rules._flag(legacy_non_po) if legacy_non_po else False))
    vendor_approved = bool(facts.get("vendor_approved", True))
    old_id = request.id
    cancel_active(
        db,
        ctx,
        request.organization_id,
        request.entity_type,
        request.entity_id,
        f"Re-routed: {reason}",
    )
    new = open_request(
        db,
        organization_id=request.organization_id,
        actor=ctx,
        entity_type=request.entity_type,
        entity_id=request.entity_id,
        entity_revision=request.entity_revision,
        amount=request.amount,
        currency=request.currency,
        project_id=request.project_id,
        requested_by=request.requested_by_user_id,
        excluded_user_ids={uuid.UUID(u) for u in request.excluded_user_ids_json},
        non_po=non_po,
        vendor_approved=vendor_approved,
    )
    record_audit(
        db,
        ctx=ctx,
        action="approval.rerouted",
        entity_type=request.entity_type.value,
        entity_id=request.entity_id,
        before={"approval_request_id": old_id, "policy": snapshot.get("policy_key")},
        after={
            "approval_request_id": new.id,
            "policy": new.policy_snapshot_json.get("policy_key"),
            "policy_version": new.policy_version,
        },
        reason=reason,
    )
    return new


def summary(db: Session, request: ApprovalRequest) -> dict[str, Any]:
    names = {
        u.id: u.full_name
        for u in db.scalars(
            select(User).where(
                User.id.in_(
                    {s.decided_by_user_id for s in slots_of(db, request) if s.decided_by_user_id}
                    | {s.approver_user_id for s in slots_of(db, request) if s.approver_user_id}
                )
            )
        )
    }
    return {
        "id": request.id,
        "status": request.status,
        "current_step": request.current_step,
        "policy": request.policy_snapshot_json,
        "policy_version": request.policy_version,
        "amount": request.amount,
        "due_at": request.due_at,
        "created_at": request.created_at,
        "completed_at": request.completed_at,
        "outcome_reason": request.outcome_reason,
        "steps": [
            {
                "id": s.id,
                "step_number": s.step_number,
                "status": s.status,
                "approver_roles": s.approver_roles_json,
                "approver_user_id": s.approver_user_id,
                "approver_name": names.get(s.approver_user_id) if s.approver_user_id else None,
                "decided_by_name": names.get(s.decided_by_user_id)
                if s.decided_by_user_id
                else None,
                "decided_role": s.decided_role,
                "decision_comment": s.decision_comment,
                "decided_at": s.decided_at,
                "due_at": s.due_at,
            }
            for s in slots_of(db, request)
        ],
    }
