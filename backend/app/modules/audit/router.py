"""Read access to the append-only audit trail (CLAUDE.md §8.1 "Audit Log", §8.3 timeline).

* ``GET /audit-logs``: the organization's full trail, for ``audit:read`` holders.
* ``GET /invoices/{id}/timeline`` and ``/purchase-orders/{id}/timeline``: the history of one
  record and its related records (exceptions, approvals, deliveries, source document), for
  anyone who may read that record. Snapshots were redacted when written.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.pagination import Page, PageParams, page_params, paginate
from app.core.permissions import Permission
from app.core.schemas import ResponseModel
from app.core.tenancy import OrgContext
from app.modules.approvals.models import ApprovalRequest
from app.modules.audit.models import AuditLog
from app.modules.auth.dependencies import require
from app.modules.exceptions.models import WorkException
from app.modules.invoices import service as invoices
from app.modules.purchase_orders import service as po_service
from app.modules.receiving.models import DeliveryRecord
from app.modules.users.models import User

router = APIRouter(tags=["audit"])
DbSession = Annotated[Session, Depends(get_db)]


class AuditEntryOut(ResponseModel):
    id: uuid.UUID
    created_at: datetime
    actor_type: str
    actor_id: uuid.UUID | None
    actor_name: str | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    reason: str | None
    request_id: str | None


def _present(db: Session, rows: Iterable[AuditLog]) -> list[AuditEntryOut]:
    rows = list(rows)
    names = dict(
        db.execute(
            select(User.id, User.full_name).where(
                User.id.in_({r.actor_id for r in rows if r.actor_id})
            )
        ).all()
    )
    return [
        AuditEntryOut(
            id=r.id,
            created_at=r.created_at,
            actor_type=r.actor_type.value,
            actor_id=r.actor_id,
            actor_name=names.get(r.actor_id) if r.actor_id else None,
            action=r.action,
            entity_type=r.entity_type,
            entity_id=r.entity_id,
            before=r.before_json,
            after=r.after_json,
            reason=r.reason,
            request_id=r.request_id,
        )
        for r in rows
    ]


@router.get("/audit-logs", response_model=Page[AuditEntryOut])
def list_audit_logs(
    ctx: Annotated[OrgContext, Depends(require(Permission.AUDIT_READ))],
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    action: Annotated[
        str | None, Query(max_length=100, description="Prefix, e.g. invoice.")
    ] = None,
    entity_type: Annotated[str | None, Query(max_length=60)] = None,
    entity_id: Annotated[uuid.UUID | None, Query()] = None,
    actor_id: Annotated[uuid.UUID | None, Query()] = None,
    since: Annotated[datetime | None, Query()] = None,
    until: Annotated[datetime | None, Query()] = None,
) -> Page[AuditEntryOut]:
    stmt = select(AuditLog).where(AuditLog.organization_id == ctx.organization_id)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action, autoescape=True))
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if actor_id:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
    if until:
        stmt = stmt.where(AuditLog.created_at < until)
    rows, total = paginate(db, stmt.order_by(AuditLog.created_at.desc(), AuditLog.id), params)
    return Page(items=_present(db, rows), total=total, limit=params.limit, offset=params.offset)


TIMELINE_LIMIT = 500


def _timeline(db: Session, org_id: uuid.UUID, ids: set[uuid.UUID]) -> list[AuditEntryOut]:
    """The newest ``TIMELINE_LIMIT`` events, oldest first (REP-08: a very long history must
    not hide the latest events; the full history stays available in the audit log)."""
    rows = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.organization_id == org_id, AuditLog.entity_id.in_(ids))
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(TIMELINE_LIMIT)
        )
    )
    rows.reverse()
    return _present(db, rows)


def _related(
    db: Session, org_id: uuid.UUID, entity_type: str, entity_id: uuid.UUID
) -> set[uuid.UUID]:
    ids = {entity_id}
    ids |= set(
        db.scalars(
            select(WorkException.id).where(
                WorkException.organization_id == org_id,
                WorkException.entity_type == entity_type,
                WorkException.entity_id == entity_id,
            )
        )
    )
    ids |= set(
        db.scalars(
            select(ApprovalRequest.id).where(
                ApprovalRequest.organization_id == org_id,
                ApprovalRequest.entity_id == entity_id,
            )
        )
    )
    return ids


@router.get("/invoices/{invoice_id}/timeline", response_model=list[AuditEntryOut])
def invoice_timeline(
    invoice_id: uuid.UUID,
    ctx: Annotated[OrgContext, Depends(require(Permission.INVOICES_READ))],
    db: DbSession,
) -> list[AuditEntryOut]:
    inv = invoices.load_invoice(db, ctx, invoice_id)
    ids = _related(db, inv.organization_id, "invoice", inv.id)
    if inv.source_document_id:
        ids.add(inv.source_document_id)
    return _timeline(db, inv.organization_id, ids)


@router.get("/purchase-orders/{po_id}/timeline", response_model=list[AuditEntryOut])
def purchase_order_timeline(
    po_id: uuid.UUID,
    ctx: Annotated[OrgContext, Depends(require(Permission.PURCHASE_ORDERS_READ))],
    db: DbSession,
) -> list[AuditEntryOut]:
    po = po_service.load_po(db, ctx, po_id)
    ids = _related(db, po.organization_id, "purchase_order", po.id)
    ids |= set(
        db.scalars(
            select(DeliveryRecord.id).where(
                DeliveryRecord.organization_id == po.organization_id,
                DeliveryRecord.purchase_order_id == po.id,
            )
        )
    )
    entries = _timeline(db, po.organization_id, ids)
    if not ctx.can(Permission.INVOICES_READ):
        # Site supervisors see quantities only, never prices or amounts (TRIAGE decision 6):
        # the before/after snapshots carry PO and approval amounts, so they are withheld.
        entries = [e.model_copy(update={"before": None, "after": None}) for e in entries]
    return entries
