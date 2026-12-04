from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import Field, StringConstraints
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.crud import escape_like
from app.core.database import get_db
from app.core.idempotency import idempotency_key_header, run_idempotent
from app.core.money import UnitDecimalField
from app.core.pagination import Page, PageParams, apply_sort, page_params, paginate
from app.core.permissions import Permission
from app.core.schemas import LongText, RequestModel, ResponseModel, ShortText
from app.core.tenancy import OrgContext
from app.modules.auth.dependencies import require
from app.modules.purchase_orders.models import PurchaseOrder, PurchaseOrderLine
from app.modules.receiving import service
from app.modules.receiving.models import DeliveryRecord, DeliveryStatus
from app.modules.users.models import User
from app.modules.vendors.models import Vendor

router = APIRouter(prefix="/deliveries", tags=["receiving"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.RECEIVING_READ))]
CanCreate = Annotated[OrgContext, Depends(require(Permission.RECEIVING_CREATE))]
CanReverse = Annotated[OrgContext, Depends(require(Permission.RECEIVING_REVERSE))]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
ZERO = Decimal("0")


class DeliveryLineIn(RequestModel):
    purchase_order_line_id: uuid.UUID
    quantity_delivered: UnitDecimalField
    quantity_accepted: UnitDecimalField
    quantity_damaged: UnitDecimalField = ZERO
    quantity_rejected: UnitDecimalField = ZERO
    unit_of_measure: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] | None
    ) = None
    condition_notes: LongText | None = None


class DeliveryCreate(RequestModel):
    purchase_order_id: uuid.UUID
    received_at: datetime | None = None
    delivery_location: ShortText | None = None
    carrier_reference: ShortText | None = None
    source_document_id: uuid.UUID | None = None
    notes: LongText | None = None
    lines: list[DeliveryLineIn] = Field(min_length=1, max_length=200)
    over_receipt_reason: Reason | None = None


class ReasonIn(RequestModel):
    reason: Reason


class DeliveryLineOut(ResponseModel):
    id: uuid.UUID
    purchase_order_line_id: uuid.UUID
    po_line_number: int
    description: str
    quantity_delivered: UnitDecimalField
    quantity_accepted: UnitDecimalField
    quantity_damaged: UnitDecimalField
    quantity_rejected: UnitDecimalField
    unit_of_measure: str
    condition_notes: str | None
    over_receipt_reason: str | None


class DeliveryOut(ResponseModel):
    id: uuid.UUID
    delivery_number: str
    purchase_order_id: uuid.UUID
    po_number: str
    vendor_name: str
    project_id: uuid.UUID
    received_by_user_id: uuid.UUID
    received_by_name: str
    received_at: datetime
    status: DeliveryStatus
    status_reason: str | None
    delivery_location: str | None
    carrier_reference: str | None
    source_document_id: uuid.UUID | None
    notes: str | None
    created_at: datetime


class DeliveryDetailOut(DeliveryOut):
    lines: list[DeliveryLineOut]


def _out(db: Session, deliveries: list[DeliveryRecord]) -> list[DeliveryOut]:
    if not deliveries:
        return []
    pos = {
        p.id: p.po_number
        for p in db.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.id.in_({d.purchase_order_id for d in deliveries})
            )
        )
    }
    vendors = {
        v.id: v.display_name
        for v in db.scalars(select(Vendor).where(Vendor.id.in_({d.vendor_id for d in deliveries})))
    }
    users = {
        u.id: u.full_name
        for u in db.scalars(
            select(User).where(User.id.in_({d.received_by_user_id for d in deliveries}))
        )
    }
    return [
        DeliveryOut(
            **{
                c: getattr(d, c)
                for c in (
                    "id",
                    "delivery_number",
                    "purchase_order_id",
                    "project_id",
                    "received_by_user_id",
                    "received_at",
                    "status",
                    "status_reason",
                    "delivery_location",
                    "carrier_reference",
                    "source_document_id",
                    "notes",
                    "created_at",
                )
            },
            po_number=pos[d.purchase_order_id],
            vendor_name=vendors[d.vendor_id],
            received_by_name=users.get(d.received_by_user_id, "?"),
        )
        for d in deliveries
    ]


def _detail(db: Session, delivery: DeliveryRecord) -> DeliveryDetailOut:
    lines = service.lines_of(db, delivery)
    po_lines = {
        pl.id: pl
        for pl in db.scalars(
            select(PurchaseOrderLine).where(
                PurchaseOrderLine.id.in_({ln.purchase_order_line_id for ln in lines})
            )
        )
    }
    return DeliveryDetailOut(
        **_out(db, [delivery])[0].model_dump(),
        lines=[
            DeliveryLineOut(
                **{
                    c: getattr(ln, c)
                    for c in (
                        "id",
                        "purchase_order_line_id",
                        "quantity_delivered",
                        "quantity_accepted",
                        "quantity_damaged",
                        "quantity_rejected",
                        "unit_of_measure",
                        "condition_notes",
                        "over_receipt_reason",
                    )
                },
                po_line_number=po_lines[ln.purchase_order_line_id].line_number,
                description=po_lines[ln.purchase_order_line_id].description,
            )
            for ln in lines
        ],
    )


@router.get("", response_model=Page[DeliveryOut])
def list_deliveries(
    ctx: CanRead,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    purchase_order_id: uuid.UUID | None = None,
    delivery_status: Annotated[DeliveryStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=60)] = None,
) -> Page[DeliveryOut]:
    stmt = select(DeliveryRecord).where(DeliveryRecord.organization_id == ctx.organization_id)
    if ctx.is_project_scoped:
        stmt = stmt.where(DeliveryRecord.project_id.in_(ctx.project_ids))
    if q:
        # Delivery number, carrier reference or PO number.
        term = f"%{escape_like(q)}%"
        stmt = stmt.where(
            or_(
                DeliveryRecord.delivery_number.ilike(term),
                DeliveryRecord.carrier_reference.ilike(term),
                DeliveryRecord.purchase_order_id.in_(
                    select(PurchaseOrder.id).where(
                        PurchaseOrder.organization_id == ctx.organization_id,
                        PurchaseOrder.po_number.ilike(term),
                    )
                ),
            )
        )
    if purchase_order_id:
        stmt = stmt.where(DeliveryRecord.purchase_order_id == purchase_order_id)
    if delivery_status:
        stmt = stmt.where(DeliveryRecord.status == delivery_status)
    stmt = apply_sort(
        stmt,
        params.sort,
        {
            "received_at": DeliveryRecord.received_at,
            "delivery_number": DeliveryRecord.delivery_number,
        },
        [DeliveryRecord.received_at.desc(), DeliveryRecord.id],
    )
    items, total = paginate(db, stmt, params)
    return Page(items=_out(db, items), total=total, limit=params.limit, offset=params.offset)


@router.post("", response_model=DeliveryDetailOut, status_code=status.HTTP_201_CREATED)
def record_delivery(
    body: DeliveryCreate,
    ctx: CanCreate,
    db: DbSession,
    response: Response,
    idempotency_key: Annotated[str | None, Depends(idempotency_key_header)],
) -> dict[str, Any]:
    def create() -> dict[str, Any]:
        delivery = service.record_delivery(
            db,
            ctx,
            purchase_order_id=body.purchase_order_id,
            received_at=body.received_at,
            delivery_location=body.delivery_location,
            carrier_reference=body.carrier_reference,
            source_document_id=body.source_document_id,
            notes=body.notes,
            lines=[service.LineInput(**ln.model_dump()) for ln in body.lines],
            over_receipt_reason=body.over_receipt_reason,
        )
        result: dict[str, Any] = _detail(db, delivery).model_dump(mode="json")
        return result

    result, replayed = run_idempotent(
        db, ctx, idempotency_key, "POST /deliveries", body.model_dump(mode="json"), create
    )
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result


@router.get("/{delivery_id}", response_model=DeliveryDetailOut)
def get_delivery(delivery_id: uuid.UUID, ctx: CanRead, db: DbSession) -> DeliveryDetailOut:
    return _detail(db, service.load_delivery(db, ctx, delivery_id))


@router.post("/{delivery_id}/reverse", response_model=DeliveryDetailOut)
def reverse_delivery(
    delivery_id: uuid.UUID, body: ReasonIn, ctx: CanReverse, db: DbSession
) -> DeliveryDetailOut:
    delivery = service.load_delivery(db, ctx, delivery_id, for_update=True)
    service.reverse(db, ctx, delivery, body.reason)
    db.commit()
    return _detail(db, delivery)


@router.post("/{delivery_id}/dispute", response_model=DeliveryDetailOut)
def dispute_delivery(
    delivery_id: uuid.UUID, body: ReasonIn, ctx: CanCreate, db: DbSession
) -> DeliveryDetailOut:
    delivery = service.load_delivery(db, ctx, delivery_id, for_update=True)
    service.dispute(db, ctx, delivery, body.reason)
    db.commit()
    return _detail(db, delivery)
