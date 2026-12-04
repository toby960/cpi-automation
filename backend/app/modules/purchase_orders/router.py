from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.crud import escape_like
from app.core.database import get_db
from app.core.idempotency import idempotency_key_header, run_idempotent
from app.core.pagination import Page, PageParams, apply_sort, page_params, paginate
from app.core.permissions import Permission
from app.core.tenancy import OrgContext
from app.modules.approvals import service as approvals
from app.modules.approvals.dependencies import require_audited_decision
from app.modules.approvals.models import ApprovalEntity
from app.modules.auth.dependencies import require
from app.modules.projects.models import Project
from app.modules.purchase_orders import rules, service
from app.modules.purchase_orders.models import POStatus, PurchaseOrder, PurchaseOrderVersion
from app.modules.purchase_orders.schemas import (
    AcknowledgeIn,
    ApprovalOut,
    ApprovalStateOut,
    DecisionIn,
    POCreate,
    PODetailOut,
    POLineOut,
    PORevise,
    POSummaryOut,
    POUpdate,
    POVersionOut,
    ReasonIn,
    Ref,
    VersionIn,
)
from app.modules.users.models import User
from app.modules.vendors.models import Vendor

router = APIRouter(prefix="/purchase-orders", tags=["purchase-orders"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.PURCHASE_ORDERS_READ))]
CanManage = Annotated[OrgContext, Depends(require(Permission.PURCHASE_ORDERS_MANAGE))]
# Refused attempts by roles without approval authority are audited (scenario 7, APR-04).
CanApprove = Annotated[
    OrgContext,
    Depends(
        require_audited_decision(
            Permission.PURCHASE_ORDERS_APPROVE, ApprovalEntity.PURCHASE_ORDER, "po_id"
        )
    ),
]
IdemKey = Annotated[str | None, Depends(idempotency_key_header)]


def _refs(
    db: Session, pos: list[PurchaseOrder]
) -> tuple[dict[uuid.UUID, Ref], dict[uuid.UUID, Ref]]:
    projects = {
        p.id: Ref(id=p.id, label=f"{p.project_code} · {p.name}")
        for p in db.scalars(select(Project).where(Project.id.in_({po.project_id for po in pos})))
    }
    vendors = {
        v.id: Ref(id=v.id, label=v.display_name)
        for v in db.scalars(select(Vendor).where(Vendor.id.in_({po.vendor_id for po in pos})))
    }
    return projects, vendors


def _summary(
    po: PurchaseOrder, projects: dict[uuid.UUID, Ref], vendors: dict[uuid.UUID, Ref]
) -> dict[str, Any]:
    return {
        "id": po.id,
        "po_number": po.po_number,
        "status": po.status,
        "project": projects[po.project_id],
        "vendor": vendors[po.vendor_id],
        "order_date": po.order_date,
        "expected_delivery_date": po.expected_delivery_date,
        "currency": po.currency,
        "total_amount": po.total_amount,
        "revision": po.revision,
        "version": po.version,
        "created_at": po.created_at,
    }


def detail(db: Session, ctx: OrgContext, po: PurchaseOrder) -> PODetailOut:
    projects, vendors = _refs(db, [po])
    lines = service.lines_of(db, po)
    receipts = service.receipts_for(db, po, lines)
    history = approvals.requests_for(db, po.organization_id, ApprovalEntity.PURCHASE_ORDER, po.id)
    state = approvals.state_for(db, ctx, service.active_request(db, po))
    decided = [
        (r, st)
        for r in history
        for st in approvals.slots_of(db, r)
        if st.decided_by_user_id is not None
    ]
    names = {
        u.id: u.full_name
        for u in db.scalars(
            select(User).where(User.id.in_({st.decided_by_user_id for _, st in decided}))
        )
    }
    versions = db.scalars(
        select(PurchaseOrderVersion)
        .where(PurchaseOrderVersion.purchase_order_id == po.id)
        .order_by(PurchaseOrderVersion.revision.desc())
    )
    out = PODetailOut(
        **_summary(po, projects, vendors),
        delivery_address=po.delivery_address,
        payment_terms=po.payment_terms,
        notes=po.notes,
        subtotal=po.subtotal,
        tax_amount=po.tax_amount,
        shipping_amount=po.shipping_amount,
        sent_revision=po.sent_revision,
        vendor_reference=po.vendor_reference,
        status_reason=po.status_reason,
        submitted_at=po.submitted_at,
        approved_at=po.approved_at,
        sent_at=po.sent_at,
        acknowledged_at=po.acknowledged_at,
        closed_at=po.closed_at,
        cancelled_at=po.cancelled_at,
        created_by_user_id=po.created_by_user_id,
        lines=[
            POLineOut(
                **{
                    c: getattr(ln, c)
                    for c in (
                        "id",
                        "line_number",
                        "material_id",
                        "description",
                        "quantity_ordered",
                        "quantity_cancelled",
                        "unit_of_measure",
                        "unit_price",
                        "line_total",
                        "cost_code_id",
                        "expected_delivery_date",
                        "notes",
                    )
                },
                quantity_delivered=receipts[ln.id].delivered,
                quantity_accepted=receipts[ln.id].accepted,
                quantity_damaged=receipts[ln.id].damaged,
                quantity_rejected=receipts[ln.id].rejected,
                quantity_remaining=receipts[ln.id].remaining,
            )
            for ln in lines
        ],
        approvals=[
            ApprovalOut(
                id=st.id,
                revision=r.entity_revision,
                step_index=st.step_number,
                approver_user_id=st.decided_by_user_id,
                approver_name=names.get(st.decided_by_user_id, "?")
                if st.decided_by_user_id
                else "?",
                approver_role=st.decided_role or "",
                decision=st.status.value,
                comment=st.decision_comment,
                policy_version=f"{r.policy_snapshot_json.get('policy_key')} v{r.policy_version}",
                amount_at_decision=r.amount,
                created_at=st.decided_at,
            )
            for r, st in decided
        ],
        approval_state=ApprovalStateOut(
            policy=po.approval_policy_json if state.request else None,
            remaining_steps=state.check.remaining,
            can_approve=state.check.allowed,
            reason=state.check.reason,
            approval_request_id=state.request.id if state.request else None,
        ),
        versions=[POVersionOut.model_validate(v) for v in versions],
        can_receive=rules.can_receive(po.status, po.sent_revision),
    )
    return redact_prices(ctx, out)


def sees_prices(ctx: OrgContext) -> bool:
    """Site supervisors (no invoices:read) see quantities only, never prices or amounts
    (TRIAGE decision 6, SEC-06)."""
    return ctx.can(Permission.INVOICES_READ)


def redact_prices[T: POSummaryOut](ctx: OrgContext, out: T) -> T:
    if sees_prices(ctx):
        return out
    out.total_amount = None
    if isinstance(out, PODetailOut):
        out.subtotal = out.tax_amount = out.shipping_amount = None
        for ln in out.lines:
            ln.unit_price = ln.line_total = None
        for a in out.approvals:
            a.amount_at_decision = None
        for v in out.versions:
            v.snapshot_json = {}
        out.approval_state.policy = None
    return out


@router.get("", response_model=Page[POSummaryOut])
def list_purchase_orders(
    ctx: CanRead,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Query(max_length=60)] = None,
    po_status: Annotated[POStatus | None, Query(alias="status")] = None,
    project_id: uuid.UUID | None = None,
    vendor_id: uuid.UUID | None = None,
    receivable: bool | None = None,
) -> Page[POSummaryOut]:
    stmt = select(PurchaseOrder).where(PurchaseOrder.organization_id == ctx.organization_id)
    if ctx.is_project_scoped:
        stmt = stmt.where(PurchaseOrder.project_id.in_(ctx.project_ids))
    if q:
        stmt = stmt.where(or_(PurchaseOrder.po_number.ilike(f"%{escape_like(q)}%")))
    if po_status:
        stmt = stmt.where(PurchaseOrder.status == po_status)
    if project_id:
        stmt = stmt.where(PurchaseOrder.project_id == project_id)
    if vendor_id:
        stmt = stmt.where(PurchaseOrder.vendor_id == vendor_id)
    if receivable:
        stmt = stmt.where(
            PurchaseOrder.sent_revision.is_not(None),
            PurchaseOrder.status.notin_([POStatus.CLOSED, POStatus.CANCELLED]),
        )
    stmt = apply_sort(
        stmt,
        params.sort,
        {
            "po_number": PurchaseOrder.po_number,
            "order_date": PurchaseOrder.order_date,
            "total_amount": PurchaseOrder.total_amount,
            "status": PurchaseOrder.status,
        },
        [PurchaseOrder.created_at.desc(), PurchaseOrder.id],
    )
    items, total = paginate(db, stmt, params)
    projects, vendors = _refs(db, items) if items else ({}, {})
    return Page(
        items=[redact_prices(ctx, POSummaryOut(**_summary(po, projects, vendors))) for po in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.post("", response_model=PODetailOut, status_code=status.HTTP_201_CREATED)
def create_purchase_order(
    body: POCreate, ctx: CanManage, db: DbSession, response: Response, idempotency_key: IdemKey
) -> dict[str, Any]:
    def create() -> dict[str, Any]:
        po = service.create(
            db,
            ctx,
            project_id=body.project_id,
            vendor_id=body.vendor_id,
            order_date=body.order_date,
            header=body.model_dump(
                include={
                    "expected_delivery_date",
                    "delivery_address",
                    "payment_terms",
                    "tax_amount",
                    "shipping_amount",
                    "notes",
                }
            ),
            lines_in=body.lines,
        )
        result: dict[str, Any] = detail(db, ctx, po).model_dump(mode="json")
        return result

    result, replayed = run_idempotent(
        db, ctx, idempotency_key, "POST /purchase-orders", body.model_dump(mode="json"), create
    )
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result


@router.get("/{po_id}", response_model=PODetailOut)
def get_purchase_order(po_id: uuid.UUID, ctx: CanRead, db: DbSession) -> PODetailOut:
    return detail(db, ctx, service.load_po(db, ctx, po_id))


@router.patch("/{po_id}", response_model=PODetailOut)
def update_purchase_order(
    po_id: uuid.UUID, body: POUpdate, ctx: CanManage, db: DbSession
) -> PODetailOut:
    po = service.load_po(db, ctx, po_id, for_update=True)
    changes = body.model_dump(exclude_unset=True, exclude={"version", "lines"})
    service.update_draft(db, ctx, po, body.version, changes, body.lines)
    db.commit()
    return detail(db, ctx, po)


def _action(po_id: uuid.UUID, ctx: OrgContext, db: Session, fn: Any, *args: Any) -> PODetailOut:
    po = service.load_po(db, ctx, po_id, for_update=True)
    fn(db, ctx, po, *args)
    db.commit()
    return detail(db, ctx, po)


@router.post("/{po_id}/submit", response_model=PODetailOut)
def submit(po_id: uuid.UUID, body: VersionIn, ctx: CanManage, db: DbSession) -> PODetailOut:
    return _action(po_id, ctx, db, service.submit, body.version)


@router.post("/{po_id}/approve", response_model=PODetailOut)
def approve(po_id: uuid.UUID, body: DecisionIn, ctx: CanApprove, db: DbSession) -> PODetailOut:
    return _action(po_id, ctx, db, service.approve, body.version, body.comment)


@router.post("/{po_id}/reject", response_model=PODetailOut)
def reject(po_id: uuid.UUID, body: ReasonIn, ctx: CanApprove, db: DbSession) -> PODetailOut:
    return _action(po_id, ctx, db, service.reject, body.version, body.reason)


@router.post("/{po_id}/send", response_model=PODetailOut)
def send(po_id: uuid.UUID, body: VersionIn, ctx: CanManage, db: DbSession) -> PODetailOut:
    return _action(po_id, ctx, db, service.send, body.version)


@router.post("/{po_id}/acknowledge", response_model=PODetailOut)
def acknowledge(
    po_id: uuid.UUID, body: AcknowledgeIn, ctx: CanManage, db: DbSession
) -> PODetailOut:
    return _action(po_id, ctx, db, service.acknowledge, body.version, body.vendor_reference)


@router.post("/{po_id}/revise", response_model=PODetailOut)
def revise(po_id: uuid.UUID, body: PORevise, ctx: CanManage, db: DbSession) -> PODetailOut:
    po = service.load_po(db, ctx, po_id, for_update=True)
    service.revise(
        db,
        ctx,
        po,
        body.version,
        reason=body.reason,
        header=body.model_dump(
            include={
                "expected_delivery_date",
                "delivery_address",
                "payment_terms",
                "tax_amount",
                "shipping_amount",
                "notes",
            }
        ),
        lines_in=body.lines,
    )
    db.commit()
    return detail(db, ctx, po)


@router.post("/{po_id}/cancel", response_model=PODetailOut)
def cancel(po_id: uuid.UUID, body: ReasonIn, ctx: CanManage, db: DbSession) -> PODetailOut:
    return _action(po_id, ctx, db, service.cancel, body.version, body.reason)


@router.post("/{po_id}/close", response_model=PODetailOut)
def close(po_id: uuid.UUID, body: ReasonIn, ctx: CanManage, db: DbSession) -> PODetailOut:
    return _action(po_id, ctx, db, service.close, body.version, body.reason)
