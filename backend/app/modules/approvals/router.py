from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import ConflictError, NotFoundError
from app.core.permissions import Permission, Role
from app.core.schemas import RequestModel
from app.core.tenancy import OrgContext
from app.modules.approvals import rules, service
from app.modules.approvals.dependencies import require_audited_decision
from app.modules.approvals.models import (
    ApprovalEntity,
    ApprovalPolicy,
    ApprovalRequest,
    RequestStatus,
)
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import require
from app.modules.notifications import service as notifications
from app.modules.organizations.models import MembershipStatus, OrganizationMembership
from app.modules.projects.models import Project

router = APIRouter(tags=["approvals"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.APPROVALS_READ))]
CanDecide = Annotated[
    OrgContext,
    Depends(require_audited_decision(Permission.APPROVALS_DECIDE, None, "request_id")),
]
CanManagePolicies = Annotated[OrgContext, Depends(require(Permission.APPROVAL_POLICIES_MANAGE))]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


class DecisionIn(RequestModel):
    decision: Literal["approve", "reject"]
    comment: Comment | None = None


class ReassignIn(RequestModel):
    user_id: uuid.UUID
    reason: Reason


class RerouteIn(RequestModel):
    reason: Reason


class StepIn(RequestModel):
    step: int = Field(ge=1, le=10)
    any_of_roles: list[str] = Field(min_length=1)
    project_scoped: bool = False
    count: int = Field(default=1, ge=1, le=5)


class PolicyIn(RequestModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
    document_type: ApprovalEntity
    priority: int = Field(ge=0, le=1000)
    conditions: dict[str, Any]
    steps: list[StepIn] = Field(min_length=1, max_length=10)
    due_hours: int = Field(default=48, ge=1, le=24 * 30)


def _out(db: Session, ctx: OrgContext, request: ApprovalRequest) -> dict[str, Any]:
    state = service.state_for(db, ctx, request)
    return {
        **service.summary(db, request),
        "entity_type": request.entity_type,
        "entity_id": request.entity_id,
        "entity_label": service.entity_label(db, request),
        "link": service._link(request),
        "can_decide": state.check.allowed,
        "reason": state.check.reason,
        "remaining_steps": state.check.remaining,
    }


@router.get("/approvals")
def list_approvals(
    ctx: CanRead,
    db: DbSession,
    scope: Literal["mine", "all"] = "mine",
    status: Literal["pending", "completed", "all"] = "pending",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict[str, Any]:
    """``total`` is the real number of matching requests (APR-13). ``scope=all`` pages in SQL;
    ``scope=mine`` must evaluate who can decide, which only pending requests allow, so it
    checks every pending request in scope (no hidden 500-row cut-off)."""
    stmt = select(ApprovalRequest).where(ApprovalRequest.organization_id == ctx.organization_id)
    if ctx.is_project_scoped:
        stmt = stmt.where(ApprovalRequest.project_id.in_(ctx.project_ids))
    if status == "pending" or scope == "mine":
        stmt = stmt.where(ApprovalRequest.status == RequestStatus.PENDING)
    elif status == "completed":
        stmt = stmt.where(ApprovalRequest.status != RequestStatus.PENDING)
    ordered = stmt.order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id)
    if scope == "all":
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = db.scalars(ordered.offset(offset).limit(limit))
        return {"items": [_out(db, ctx, r) for r in rows], "total": total}
    mine = [r for r in db.scalars(ordered) if service.state_for(db, ctx, r).check.allowed]
    return {
        "items": [_out(db, ctx, r) for r in mine[offset : offset + limit]],
        "total": len(mine),
    }


@router.get("/approvals/{request_id}")
def get_approval(request_id: uuid.UUID, ctx: CanRead, db: DbSession) -> dict[str, Any]:
    return _out(db, ctx, service.load_request(db, ctx, request_id))


@router.post("/approvals/{request_id}/decision")
def decide(
    request_id: uuid.UUID, body: DecisionIn, ctx: CanDecide, db: DbSession
) -> dict[str, Any]:
    request = service.load_request(db, ctx, request_id, for_update=True)
    service.decide(db, ctx, request, body.decision, body.comment)
    db.commit()
    return _out(db, ctx, request)


@router.post("/approvals/{request_id}/steps/{step_id}/reassign")
def reassign(
    request_id: uuid.UUID, step_id: uuid.UUID, body: ReassignIn, ctx: CanRead, db: DbSession
) -> dict[str, Any]:
    request = service.load_request(db, ctx, request_id, for_update=True)
    service.reassign(db, ctx, request, step_id, body.user_id, body.reason)
    db.commit()
    return _out(db, ctx, request)


@router.get("/approvals/{request_id}/steps/{step_id}/reassign-targets")
def reassign_targets(
    request_id: uuid.UUID, step_id: uuid.UUID, ctx: CanRead, db: DbSession
) -> list[dict[str, Any]]:
    """People this pending step can be delegated to (eligible roles, project access, not
    excluded, not already decided). Lets the UI offer only valid choices (APR-09)."""
    request = service.load_request(db, ctx, request_id)
    return [
        {"id": u.id, "full_name": u.full_name}
        for u in service.reassign_targets(db, ctx, request, step_id)
    ]


@router.post("/approvals/{request_id}/reroute")
def reroute(request_id: uuid.UUID, body: RerouteIn, ctx: CanRead, db: DbSession) -> dict[str, Any]:
    """Cancel a stuck request and route the record again under the current policies
    (owner/finance; audited as ``approval.rerouted``). Returns the new request."""
    request = service.load_request(db, ctx, request_id, for_update=True)
    new = service.reroute(db, ctx, request, body.reason)
    db.commit()
    return _out(db, ctx, new)


# --- Policies ---------------------------------------------------------------------------------


def _policy_out(p: ApprovalPolicy) -> dict[str, Any]:
    return {
        "id": p.id,
        "policy_key": p.policy_key,
        "name": p.name,
        "document_type": p.document_type,
        "priority": p.priority,
        "conditions": p.conditions_json,
        "steps": p.steps_json,
        "due_hours": p.due_hours,
        "active": p.active,
        "version": p.version,
        "updated_at": p.updated_at,
    }


@router.get("/approval-policies")
def list_policies(
    ctx: CanRead, db: DbSession, include_inactive: bool = False
) -> list[dict[str, Any]]:
    service.ensure_default_policies(db, ctx.organization_id)
    db.commit()
    stmt = select(ApprovalPolicy).where(ApprovalPolicy.organization_id == ctx.organization_id)
    if not include_inactive:
        stmt = stmt.where(ApprovalPolicy.active.is_(True))
    return [
        _policy_out(p)
        for p in db.scalars(
            stmt.order_by(
                ApprovalPolicy.document_type, ApprovalPolicy.priority, ApprovalPolicy.version
            )
        )
    ]


def _notify_policy_change(db: Session, ctx: OrgContext, p: ApprovalPolicy, action: str) -> None:
    """Approval rules are a financial control: owners and finance hear about changes."""
    users = db.scalars(
        select(OrganizationMembership.user_id).where(
            OrganizationMembership.organization_id == ctx.organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
            OrganizationMembership.role.in_([Role.OWNER, Role.FINANCE_CONTROLLER]),
        )
    )
    notifications.notify(
        db,
        organization_id=ctx.organization_id,
        user_ids=[u for u in users if u != ctx.user_id],
        kind="policy_changed",
        title=f"Approval policy {action}: {p.name} (v{p.version})",
        body="An approval policy was changed. Review it under Settings > Approval policies.",
        dedupe_key=f"policy:{p.id}:{action}",
        link="/settings/approval-policies",
    )


def _check_policy(
    db: Session,
    ctx: OrgContext,
    body: PolicyIn,
    steps: list[dict[str, Any]],
    replacing_key: str | None,
) -> dict[str, Any]:
    """Typed conditions (APR-01/02), completable steps (APR-03), no silent priority tie with an
    overlapping policy (APR-07). Returns the normalized conditions."""
    conditions = rules.validate_policy(body.conditions, steps, body.document_type.value)
    project_ids = conditions.get("project_ids") or []
    if project_ids:
        known = set(
            db.scalars(
                select(Project.id).where(
                    Project.organization_id == ctx.organization_id,
                    Project.id.in_([uuid.UUID(p) for p in project_ids]),
                )
            )
        )
        if len(known) != len(project_ids):
            raise rules.PolicyError("project_ids contains a project that does not exist")
    reason = rules.unfillable_reason(steps, service.approver_members(db, ctx.organization_id))
    if reason:
        raise rules.PolicyError(reason)
    for other in db.scalars(
        select(ApprovalPolicy).where(
            ApprovalPolicy.organization_id == ctx.organization_id,
            ApprovalPolicy.document_type == body.document_type,
            ApprovalPolicy.active.is_(True),
            ApprovalPolicy.priority == body.priority,
        )
    ):
        if other.policy_key != replacing_key and rules.overlaps(conditions, other.conditions_json):
            raise rules.PolicyError(
                f"Priority {body.priority} is already used by the overlapping policy "
                f"'{other.name}'; choose a different priority so the order is explicit"
            )
    return conditions


def _save(
    db: Session,
    ctx: OrgContext,
    body: PolicyIn,
    key: str,
    version: int,
    replacing_key: str | None = None,
) -> ApprovalPolicy:
    steps = [s.model_dump() for s in body.steps]
    conditions = _check_policy(db, ctx, body, steps, replacing_key)
    p = ApprovalPolicy(
        organization_id=ctx.organization_id,
        policy_key=key,
        name=body.name,
        document_type=body.document_type,
        priority=body.priority,
        conditions_json=conditions,
        steps_json=steps,
        due_hours=body.due_hours,
        active=True,
        version=version,
        created_by_user_id=ctx.user_id,
    )
    db.add(p)
    db.flush()
    return p


@router.post("/approval-policies", status_code=201)
def create_policy(body: PolicyIn, ctx: CanManagePolicies, db: DbSession) -> dict[str, Any]:
    service.ensure_default_policies(db, ctx.organization_id)
    p = _save(db, ctx, body, f"custom-{uuid.uuid4().hex[:8]}", 1)
    record_audit(
        db,
        ctx=ctx,
        action="approval_policy.created",
        entity_type="approval_policy",
        entity_id=p.id,
        after=_policy_out(p),
    )
    _notify_policy_change(db, ctx, p, "created")
    db.commit()
    return _policy_out(p)


def _load_policy(db: Session, ctx: OrgContext, policy_id: uuid.UUID) -> ApprovalPolicy:
    p = db.scalars(
        select(ApprovalPolicy)
        .where(
            ApprovalPolicy.organization_id == ctx.organization_id, ApprovalPolicy.id == policy_id
        )
        .with_for_update()
    ).one_or_none()
    if p is None:
        raise NotFoundError("Approval policy not found")
    return p


@router.put("/approval-policies/{policy_id}")
def update_policy(
    policy_id: uuid.UUID, body: PolicyIn, ctx: CanManagePolicies, db: DbSession
) -> dict[str, Any]:
    """Creates version + 1; the old version stays (inactive) for existing requests."""
    old = _load_policy(db, ctx, policy_id)
    if not old.active:
        raise ConflictError("Only the active version of a policy can be edited")
    old.active = False
    db.flush()
    new = _save(db, ctx, body, old.policy_key, old.version + 1, replacing_key=old.policy_key)
    record_audit(
        db,
        ctx=ctx,
        action="approval_policy.updated",
        entity_type="approval_policy",
        entity_id=new.id,
        before=_policy_out(old),
        after=_policy_out(new),
    )
    _notify_policy_change(db, ctx, new, "updated")
    db.commit()
    return _policy_out(new)


@router.post("/approval-policies/{policy_id}/deactivate")
def deactivate_policy(
    policy_id: uuid.UUID, ctx: CanManagePolicies, db: DbSession
) -> dict[str, Any]:
    p = _load_policy(db, ctx, policy_id)
    if not p.active:
        raise ConflictError("This policy version is already inactive")
    before = _policy_out(p)
    p.active = False
    db.flush()
    record_audit(
        db,
        ctx=ctx,
        action="approval_policy.deactivated",
        entity_type="approval_policy",
        entity_id=p.id,
        before=before,
        after=_policy_out(p),
    )
    _notify_policy_change(db, ctx, p, "deactivated")
    db.commit()
    return _policy_out(p)


@router.post("/approval-policies/{policy_id}/reactivate", status_code=201)
def reactivate_policy(
    policy_id: uuid.UUID, ctx: CanManagePolicies, db: DbSession
) -> dict[str, Any]:
    """Restore a deactivated policy as a new version (APR-08). The policy is re-validated
    against today's members and other policies; history is never rewritten."""
    old = _load_policy(db, ctx, policy_id)
    active = db.scalar(
        select(ApprovalPolicy.id).where(
            ApprovalPolicy.organization_id == ctx.organization_id,
            ApprovalPolicy.policy_key == old.policy_key,
            ApprovalPolicy.active.is_(True),
        )
    )
    if active is not None:
        raise ConflictError("This policy already has an active version")
    latest = db.scalar(
        select(func.max(ApprovalPolicy.version)).where(
            ApprovalPolicy.organization_id == ctx.organization_id,
            ApprovalPolicy.policy_key == old.policy_key,
        )
    )
    body = PolicyIn(
        name=old.name,
        document_type=old.document_type,
        priority=old.priority,
        conditions=dict(old.conditions_json),
        steps=[StepIn.model_validate(s) for s in old.steps_json],
        due_hours=old.due_hours,
    )
    new = _save(db, ctx, body, old.policy_key, int(latest or old.version) + 1, old.policy_key)
    record_audit(
        db,
        ctx=ctx,
        action="approval_policy.reactivated",
        entity_type="approval_policy",
        entity_id=new.id,
        before=_policy_out(old),
        after=_policy_out(new),
    )
    _notify_policy_change(db, ctx, new, "reactivated")
    db.commit()
    return _policy_out(new)
