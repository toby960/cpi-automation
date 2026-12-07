"""Requisition use cases: draft, submit (completeness check), clarification loop,
approval through the Phase 6 engine, cancellation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crud import check_version
from app.core.errors import AppError, NotFoundError, PermissionDeniedError
from app.core.money import quantize_amount
from app.core.permissions import Permission, Role
from app.core.sequences import next_number
from app.core.tenancy import OrgContext
from app.modules.approvals import service as approvals
from app.modules.approvals.models import ApprovalEntity, ApprovalRequest
from app.modules.audit.models import AuditLog
from app.modules.audit.service import record_audit
from app.modules.cost_codes.models import CostCode
from app.modules.materials.models import Material
from app.modules.notifications import service as notifications
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
)
from app.modules.projects.access import (
    can_access_project,
    ensure_open_for_purchasing,
    ensure_project_access,
)
from app.modules.projects.models import Project
from app.modules.requisitions import rules
from app.modules.requisitions.models import Requisition, RequisitionLine, RequisitionStatus
from app.modules.users.models import User

S = RequisitionStatus


class RequisitionIncompleteError(AppError):
    status_code = 422
    code = "requisition_incomplete"


@dataclass(frozen=True)
class LineIn:
    description: str
    quantity: Decimal
    unit_of_measure: str
    material_id: uuid.UUID | None = None
    estimated_unit_price: Decimal | None = None
    cost_code_id: uuid.UUID | None = None
    specifications: dict[str, Any] | None = None
    notes: str | None = None


def load(
    db: Session, ctx: OrgContext, req_id: uuid.UUID, *, for_update: bool = False
) -> Requisition:
    stmt = select(Requisition).where(
        Requisition.organization_id == ctx.organization_id, Requisition.id == req_id
    )
    if for_update:
        stmt = stmt.with_for_update()
    req = db.scalars(stmt).one_or_none()
    if req is None:
        raise NotFoundError("Requisition not found")
    ensure_project_access(ctx, req.project_id)
    return req


def lines_of(db: Session, req: Requisition) -> list[RequisitionLine]:
    return list(
        db.scalars(
            select(RequisitionLine)
            .where(
                RequisitionLine.organization_id == req.organization_id,
                RequisitionLine.requisition_id == req.id,
            )
            .order_by(RequisitionLine.line_number)
        )
    )


def estimated_total(lines: list[RequisitionLine]) -> Decimal:
    return quantize_amount(
        sum((ln.quantity * (ln.estimated_unit_price or Decimal("0")) for ln in lines), Decimal("0"))
    )


def completeness(db: Session, req: Requisition, today: date | None = None) -> rules.Completeness:
    return rules.check_completeness(
        needed_by=req.needed_by_date,
        delivery_location=req.delivery_location,
        justification=req.justification,
        today=today or datetime.now(UTC).date(),
        lines=[
            rules.LineFacts(
                ln.line_number,
                ln.description,
                ln.quantity,
                ln.unit_of_measure,
                ln.material_id is not None,
                bool(ln.specifications_json),
                ln.cost_code_id is not None,
                ln.estimated_unit_price,
            )
            for ln in lines_of(db, req)
        ],
    )


def _project(db: Session, ctx: OrgContext, project_id: uuid.UUID) -> Project:
    project = db.scalars(
        select(Project).where(
            Project.organization_id == ctx.organization_id, Project.id == project_id
        )
    ).one_or_none()
    if project is None or not can_access_project(ctx, project.id):
        raise NotFoundError("Project not found")
    ensure_open_for_purchasing(project)
    return project


def _replace_lines(db: Session, ctx: OrgContext, req: Requisition, lines: list[LineIn]) -> None:
    mats = {ln.material_id for ln in lines if ln.material_id}
    codes = {ln.cost_code_id for ln in lines if ln.cost_code_id}
    if (
        mats
        and set(
            db.scalars(
                select(Material.id).where(
                    Material.organization_id == ctx.organization_id, Material.id.in_(mats)
                )
            )
        )
        != mats
    ):
        raise NotFoundError("Material not found")
    if (
        codes
        and set(
            db.scalars(
                select(CostCode.id).where(
                    CostCode.organization_id == ctx.organization_id, CostCode.id.in_(codes)
                )
            )
        )
        != codes
    ):
        raise NotFoundError("Cost code not found")
    for old in lines_of(db, req):
        db.delete(old)
    db.flush()
    for n, ln in enumerate(lines, start=1):
        db.add(
            RequisitionLine(
                organization_id=req.organization_id,
                requisition_id=req.id,
                line_number=n,
                material_id=ln.material_id,
                description=ln.description,
                quantity=ln.quantity,
                unit_of_measure=ln.unit_of_measure,
                estimated_unit_price=ln.estimated_unit_price,
                cost_code_id=ln.cost_code_id,
                specifications_json=ln.specifications or {},
                notes=ln.notes,
            )
        )
    db.flush()


def create(
    db: Session,
    ctx: OrgContext,
    *,
    project_id: uuid.UUID,
    needed_by: date | None,
    delivery_location: str | None,
    justification: str | None,
    notes: str | None,
    lines: list[LineIn],
) -> Requisition:
    _project(db, ctx, project_id)
    req = Requisition(
        organization_id=ctx.organization_id,
        requisition_number=next_number(db, ctx.organization_id, "REQ"),
        project_id=project_id,
        requested_by_user_id=ctx.user_id,
        needed_by_date=needed_by,
        delivery_location=delivery_location,
        justification=justification,
        notes=notes,
        status=S.DRAFT,
        version=1,
    )
    db.add(req)
    db.flush()
    _replace_lines(db, ctx, req, lines)
    record_audit(
        db,
        ctx=ctx,
        action="requisition.created",
        entity_type="requisition",
        entity_id=req.id,
        after={"number": req.requisition_number, "lines": len(lines)},
    )
    return req


def _ensure_owner_or_reviewer(ctx: OrgContext, req: Requisition) -> None:
    if req.requested_by_user_id != ctx.user_id and not ctx.can(Permission.REQUISITIONS_REVIEW):
        raise PermissionDeniedError("Only the requester or procurement can change this request")


def update(
    db: Session,
    ctx: OrgContext,
    req: Requisition,
    version: int,
    changes: dict[str, Any],
    lines: list[LineIn] | None,
) -> None:
    check_version(req.version, version)
    _ensure_owner_or_reviewer(ctx, req)
    if req.status not in rules.EDITABLE:
        raise rules.RequisitionTransitionError(
            f"{rules.article(req.status.value)} {req.status.value.replace('_', ' ')} "
            "requisition cannot be edited"
        )
    if changes.get("project_id"):
        _project(db, ctx, changes["project_id"])
    # Audit only the fields whose value changed: forms send every field, and the question
    # history shows these as "changed …".
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for k, v in changes.items():
        if getattr(req, k) != v:
            before[k], after[k] = getattr(req, k), v
            setattr(req, k, v)
    if lines is not None:
        _replace_lines(db, ctx, req, lines)
    req.version += 1
    record_audit(
        db,
        ctx=ctx,
        action="requisition.updated",
        entity_type="requisition",
        entity_id=req.id,
        before=before,
        after={**after, "lines_replaced": lines is not None},
    )


def _set(req: Requisition, target: RequisitionStatus) -> None:
    rules.ensure_transition(req.status, target)
    req.status = target
    req.version += 1


def submit(db: Session, ctx: OrgContext, req: Requisition, version: int) -> None:
    check_version(req.version, version)
    _ensure_owner_or_reviewer(ctx, req)
    check = completeness(db, req)
    if not check.ok:
        raise RequisitionIncompleteError(
            "Please answer these before submitting",
            details={"questions": check.blocking, "suggestions": check.suggestions},
        )
    _set(req, S.SUBMITTED)
    req.information_request = None
    record_audit(
        db,
        ctx=ctx,
        action="requisition.submitted",
        entity_type="requisition",
        entity_id=req.id,
        after={"suggestions": check.suggestions},
    )
    _set(req, S.PENDING_APPROVAL)
    approvals.open_request(
        db,
        organization_id=req.organization_id,
        actor=ctx,
        entity_type=ApprovalEntity.REQUISITION,
        entity_id=req.id,
        entity_revision=req.version,
        amount=estimated_total(lines_of(db, req)),
        currency=db.get_one(Organization, req.organization_id).default_currency,
        project_id=req.project_id,
        requested_by=req.requested_by_user_id,
        excluded_user_ids={req.requested_by_user_id, ctx.user_id},
    )


def request_information(
    db: Session, ctx: OrgContext, req: Requisition, version: int, message: str
) -> None:
    check_version(req.version, version)
    _set(req, S.NEEDS_INFORMATION)
    req.information_request = message
    approvals.cancel_active(
        db,
        ctx,
        req.organization_id,
        ApprovalEntity.REQUISITION,
        req.id,
        "More information requested",
    )
    record_audit(
        db,
        ctx=ctx,
        action="requisition.information_requested",
        entity_type="requisition",
        entity_id=req.id,
        reason=message,
    )
    notifications.notify(
        db,
        organization_id=req.organization_id,
        user_ids=[req.requested_by_user_id],
        kind="requisition_needs_information",
        title=f"More information needed on {req.requisition_number}",
        body=message,
        dedupe_key=f"req-info:{req.id}:{req.version}",
        entity_type="requisition",
        entity_id=req.id,
        link=f"/requisitions/{req.id}",
    )


def cancel(db: Session, ctx: OrgContext, req: Requisition, version: int, reason: str) -> None:
    check_version(req.version, version)
    _ensure_owner_or_reviewer(ctx, req)
    _set(req, S.CANCELLED)
    req.status_reason = reason
    approvals.cancel_active(
        db, ctx, req.organization_id, ApprovalEntity.REQUISITION, req.id, "Requisition cancelled"
    )
    record_audit(
        db,
        ctx=ctx,
        action="requisition.cancelled",
        entity_type="requisition",
        entity_id=req.id,
        reason=reason,
    )


def mark_sourcing(db: Session, ctx: OrgContext, req: Requisition) -> None:
    if req.status is S.APPROVED:
        _set(req, S.SOURCING)
        record_audit(
            db,
            ctx=ctx,
            action="requisition.sourcing_started",
            entity_type="requisition",
            entity_id=req.id,
        )


# --- Approval handlers ------------------------------------------------------------------------


def _req_for(db: Session, request: ApprovalRequest) -> Requisition:
    return db.scalars(
        select(Requisition)
        .where(
            Requisition.organization_id == request.organization_id,
            Requisition.id == request.entity_id,
        )
        .with_for_update()
    ).one()


def _on_approved(
    db: Session, ctx: OrgContext, request: ApprovalRequest, comment: str | None
) -> None:
    req = _req_for(db, request)
    _set(req, S.APPROVED)
    record_audit(
        db,
        ctx=ctx,
        action="requisition.approved",
        entity_type="requisition",
        entity_id=req.id,
        reason=comment,
    )
    buyers = db.scalars(
        select(OrganizationMembership.user_id).where(
            OrganizationMembership.organization_id == req.organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
            OrganizationMembership.role == Role.PROCUREMENT_MANAGER,
        )
    )
    notifications.notify(
        db,
        organization_id=req.organization_id,
        user_ids=list(buyers),
        kind="requisition_ready",
        title=f"{req.requisition_number} approved: ready for sourcing",
        body="An approved requisition is waiting for RFQs.",
        dedupe_key=f"req-ready:{req.id}",
        entity_type="requisition",
        entity_id=req.id,
        link=f"/requisitions/{req.id}",
    )


def _on_rejected(
    db: Session, ctx: OrgContext, request: ApprovalRequest, reason: str | None
) -> None:
    req = _req_for(db, request)
    _set(req, S.REJECTED)
    req.status_reason = reason
    record_audit(
        db,
        ctx=ctx,
        action="requisition.rejected",
        entity_type="requisition",
        entity_id=req.id,
        reason=reason,
    )


approvals.register_handlers(ApprovalEntity.REQUISITION, _on_approved, _on_rejected)


# Display order for edited fields (audit JSONB does not keep key order).
_FIELD_ORDER = ("needed_by_date", "delivery_location", "justification", "notes", "lines")

_QUESTION_EVENTS = (
    "requisition.information_requested",
    "requisition.updated",
    "requisition.submitted",
    "requisition.cancelled",
)


def question_history(db: Session, req: Requisition) -> list[dict[str, Any]]:
    """Procurement's questions on this request and what followed each one, rebuilt from the
    append-only audit log (no separate table): the question, who asked and when, which fields
    were edited afterwards, and who resubmitted (or cancelled) and when. The open question is
    the last entry with ``closed_at`` null. Organization-scoped through ``req``."""
    rows = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.organization_id == req.organization_id,
            AuditLog.entity_type == "requisition",
            AuditLog.entity_id == req.id,
            AuditLog.action.in_(_QUESTION_EVENTS),
        )
        .order_by(AuditLog.created_at)
    ).all()
    actor_ids = {r.actor_id for r in rows if r.actor_id}
    names = (
        {
            uid: name
            for uid, name in db.execute(
                select(User.id, User.full_name).where(User.id.in_(actor_ids))
            )
        }
        if actor_ids
        else {}
    )
    history: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for r in rows:
        who = names.get(r.actor_id) if r.actor_id else None
        if r.action == "requisition.information_requested":
            current = {
                "question": r.reason or "",
                "asked_by": who,
                "asked_at": r.created_at,
                "changed_fields": [],
                "closed_by": None,
                "closed_at": None,
                "outcome": None,
            }
            history.append(current)
        elif current is None or current["closed_at"] is not None:
            continue
        elif r.action == "requisition.updated":
            after = r.after_json or {}
            fields = [k for k in after if k != "lines_replaced"]
            if after.get("lines_replaced"):
                fields.append("lines")
            merged = set(current["changed_fields"]) | set(fields)
            current["changed_fields"] = sorted(
                merged,
                key=lambda f: (
                    _FIELD_ORDER.index(f) if f in _FIELD_ORDER else len(_FIELD_ORDER),
                    f,
                ),
            )
        else:
            current["closed_by"] = who
            current["closed_at"] = r.created_at
            current["outcome"] = (
                "resubmitted" if r.action == "requisition.submitted" else "cancelled"
            )
    return history
