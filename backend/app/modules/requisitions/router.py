"""Requisitions, RFQs and quotations API (Phase 7)."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import Field, StringConstraints, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crud import check_version, escape_like
from app.core.database import get_db
from app.core.idempotency import idempotency_key_header, run_idempotent
from app.core.money import AmountField, CurrencyField, UnitDecimalField, to_json_dict
from app.core.pagination import PageParams, apply_sort, page_params, paginate
from app.core.permissions import Permission
from app.core.schemas import LongText, RequestModel, ShortText
from app.core.tenancy import OrgContext
from app.modules.approvals import service as approvals
from app.modules.approvals.models import ApprovalEntity
from app.modules.auth.dependencies import require
from app.modules.projects.models import Project
from app.modules.purchase_orders.router import sees_prices
from app.modules.requisitions import service
from app.modules.requisitions.models import Requisition, RequisitionStatus
from app.modules.sourcing import service as sourcing
from app.modules.sourcing.models import RFQ, Quotation, RFQRecipient
from app.modules.users.models import User
from app.modules.vendors.models import Vendor

router = APIRouter(tags=["requisitions"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.REQUISITIONS_READ))]
CanCreate = Annotated[OrgContext, Depends(require(Permission.REQUISITIONS_CREATE))]
CanReview = Annotated[OrgContext, Depends(require(Permission.REQUISITIONS_REVIEW))]
CanSource = Annotated[OrgContext, Depends(require(Permission.SOURCING_MANAGE))]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]
Unit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
IdemKey = Annotated[str | None, Depends(idempotency_key_header)]


class ReqLineIn(RequestModel):
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    quantity: UnitDecimalField
    unit_of_measure: Unit
    material_id: uuid.UUID | None = None
    estimated_unit_price: UnitDecimalField | None = None
    cost_code_id: uuid.UUID | None = None
    specifications: dict[str, str] | None = None
    notes: LongText | None = None

    @field_validator("quantity")
    @classmethod
    def _positive_qty(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("Quantity must be greater than zero")
        return v

    @field_validator("estimated_unit_price")
    @classmethod
    def _price_not_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("Estimated unit price cannot be negative")
        return v


class ReqCreate(RequestModel):
    project_id: uuid.UUID
    needed_by_date: date | None = None
    delivery_location: ShortText | None = None
    justification: LongText | None = None
    notes: LongText | None = None
    lines: list[ReqLineIn] = Field(min_length=1, max_length=100)


class ReqUpdate(RequestModel):
    version: int
    needed_by_date: date | None = None
    delivery_location: ShortText | None = None
    justification: LongText | None = None
    notes: LongText | None = None
    lines: list[ReqLineIn] | None = Field(default=None, min_length=1, max_length=100)


class VersionIn(RequestModel):
    version: int


class MessageIn(RequestModel):
    version: int
    message: Reason


class CancelIn(RequestModel):
    version: int
    reason: Reason


class RFQIn(RequestModel):
    vendor_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    response_due_date: date | None = None
    message: LongText | None = None

    @field_validator("response_due_date")
    @classmethod
    def _not_past(cls, v: date | None) -> date | None:
        # One day of slack for timezones ahead of UTC.
        if v is not None and v < datetime.now(UTC).date() - timedelta(days=1):
            raise ValueError("The response due date cannot be in the past")
        return v


class QuoteLineIn(RequestModel):
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    quantity: UnitDecimalField
    unit_price: UnitDecimalField
    unit_of_measure: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] | None
    ) = None
    line_total: AmountField | None = None
    lead_time: ShortText | None = None
    requisition_line_item_id: uuid.UUID | None = None

    @field_validator("quantity")
    @classmethod
    def _positive_qty(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("Quoted quantity must be greater than zero")
        return v

    @field_validator("unit_price", "line_total")
    @classmethod
    def _not_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("Prices cannot be negative")
        return v


class QuoteIn(RequestModel):
    vendor_id: uuid.UUID
    quote_number: ShortText | None = None
    quote_date: date | None = None
    valid_until: date | None = None
    currency: CurrencyField = "USD"
    tax_amount: AmountField | None = None
    shipping_amount: AmountField | None = None
    total_amount: AmountField | None = None
    delivery_days: int | None = Field(default=None, ge=0, le=3650)
    payment_terms: ShortText | None = None
    notes: LongText | None = None
    lines: list[QuoteLineIn] = Field(min_length=1, max_length=200)
    source_document_id: uuid.UUID | None = Field(
        default=None,
        description="Quotation document this manual entry was keyed from (keeps it traceable "
        "when the document's extraction cannot be used)",
    )

    @field_validator("tax_amount", "shipping_amount", "total_amount")
    @classmethod
    def _amount_not_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("Amounts cannot be negative")
        return v

    @model_validator(mode="after")
    def _dates_ordered(self) -> QuoteIn:
        if self.quote_date and self.valid_until and self.valid_until < self.quote_date:
            raise ValueError("valid_until cannot be before quote_date")
        return self


class QuoteFromDocIn(RequestModel):
    document_id: uuid.UUID
    vendor_id: uuid.UUID | None = None


class MapLineIn(RequestModel):
    requisition_line_item_id: uuid.UUID | None


class SelectIn(RequestModel):
    quotation_id: uuid.UUID
    reason: LongText | None = None


def _lines_in(lines: list[ReqLineIn]) -> list[service.LineIn]:
    return [
        service.LineIn(
            description=ln.description,
            quantity=ln.quantity,
            unit_of_measure=ln.unit_of_measure,
            material_id=ln.material_id,
            estimated_unit_price=ln.estimated_unit_price,
            cost_code_id=ln.cost_code_id,
            specifications=ln.specifications,
            notes=ln.notes,
        )
        for ln in lines
    ]


def _summary(db: Session, ctx: OrgContext, req: Requisition) -> dict[str, Any]:
    project = db.get_one(Project, req.project_id)
    requester = db.get(User, req.requested_by_user_id)
    prices = sees_prices(ctx)
    return {
        "id": req.id,
        "requisition_number": req.requisition_number,
        "status": req.status,
        "project": {"id": project.id, "label": f"{project.project_code} · {project.name}"},
        "requested_by": requester.full_name if requester else None,
        "requested_by_user_id": req.requested_by_user_id,
        "needed_by_date": req.needed_by_date,
        "estimated_total": service.estimated_total(service.lines_of(db, req)) if prices else None,
        "version": req.version,
        "created_at": req.created_at,
    }


def detail(db: Session, ctx: OrgContext, req: Requisition) -> dict[str, Any]:
    check = service.completeness(db, req)
    history = approvals.requests_for(db, req.organization_id, ApprovalEntity.REQUISITION, req.id)
    rfqs = list(
        db.scalars(select(RFQ).where(RFQ.requisition_id == req.id).order_by(RFQ.created_at))
    )
    vendors = {
        v.id: v.display_name
        for v in db.scalars(select(Vendor).where(Vendor.organization_id == req.organization_id))
    }
    quotes = list(
        db.scalars(
            select(Quotation)
            .where(Quotation.requisition_id == req.id)
            .order_by(Quotation.created_at)
        )
    )
    prices = sees_prices(ctx)
    comp = sourcing.comparison(db, req) if quotes and prices else None
    return to_json_dict(
        {
            **_summary(db, ctx, req),
            "delivery_location": req.delivery_location,
            "justification": req.justification,
            "notes": req.notes,
            "information_request": req.information_request,
            "status_reason": req.status_reason,
            "purchase_order_id": req.purchase_order_id,
            "selected_quotation_id": req.selected_quotation_id,
            "lines": [
                {
                    "id": ln.id,
                    "line_number": ln.line_number,
                    "material_id": ln.material_id,
                    "description": ln.description,
                    "quantity": ln.quantity,
                    "unit_of_measure": ln.unit_of_measure,
                    "estimated_unit_price": ln.estimated_unit_price if prices else None,
                    "cost_code_id": ln.cost_code_id,
                    "specifications": ln.specifications_json,
                    "notes": ln.notes,
                }
                for ln in service.lines_of(db, req)
            ],
            "completeness": {"blocking": check.blocking, "suggestions": check.suggestions},
            "questions": service.question_history(db, req),
            "approval_request_id": history[-1].id if history else None,
            "rfqs": [
                {
                    "id": r.id,
                    "rfq_number": r.rfq_number,
                    "status": r.status,
                    "subject": r.subject,
                    "message_body": r.message_body,
                    "response_due_date": r.response_due_date,
                    "sent_at": r.sent_at,
                    "recipients": [
                        {
                            "vendor_id": x.vendor_id,
                            "vendor_name": vendors.get(x.vendor_id),
                            "contact_email": x.contact_email,
                            "status": x.status,
                        }
                        for x in db.scalars(select(RFQRecipient).where(RFQRecipient.rfq_id == r.id))
                    ],
                }
                for r in rfqs
            ],
            "quotations": [
                {
                    "id": q.id,
                    "vendor_id": q.vendor_id,
                    "vendor_name": vendors.get(q.vendor_id),
                    "quote_number": q.quote_number,
                    "quote_date": q.quote_date,
                    "valid_until": q.valid_until,
                    "total_amount": q.total_amount,
                    "tax_amount": q.tax_amount,
                    "shipping_amount": q.shipping_amount,
                    "delivery_days": q.delivery_days,
                    "payment_terms": q.payment_terms,
                    "status": q.status,
                    "source_document_id": q.source_document_id,
                    "lines": [
                        {
                            "id": ln.id,
                            "description": ln.description,
                            "quantity": ln.quantity,
                            "unit_of_measure": ln.unit_of_measure,
                            "unit_price": ln.unit_price,
                            "line_total": ln.line_total,
                            "lead_time": ln.lead_time,
                            "requisition_line_item_id": ln.requisition_line_item_id,
                            "mapping": ln.mapping,
                        }
                        for ln in sourcing.quote_lines(db, q)
                    ],
                }
                for q in (quotes if prices else [])
            ],
            "comparison": {
                "recommended_quotation_id": comp.recommended_id,
                "reasons": comp.reasons,
                "evaluations": [asdict(e) for e in comp.evaluations],
            }
            if comp
            else None,
        }
    )


# --- Requisitions -------------------------------------------------------------------------------


@router.get("/requisitions")
def list_requisitions(
    ctx: CanRead,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    req_status: Annotated[RequisitionStatus | None, Query(alias="status")] = None,
    mine: bool = False,
    q: Annotated[str | None, Query(max_length=60)] = None,
) -> dict[str, Any]:
    stmt = select(Requisition).where(Requisition.organization_id == ctx.organization_id)
    if ctx.is_project_scoped:
        stmt = stmt.where(Requisition.project_id.in_(ctx.project_ids))
    if q:
        stmt = stmt.where(Requisition.requisition_number.ilike(f"%{escape_like(q)}%"))
    if req_status:
        stmt = stmt.where(Requisition.status == req_status)
    if mine:
        stmt = stmt.where(Requisition.requested_by_user_id == ctx.user_id)
    stmt = apply_sort(
        stmt,
        params.sort,
        {"needed_by_date": Requisition.needed_by_date, "created_at": Requisition.created_at},
        [Requisition.created_at.desc(), Requisition.id],
    )
    items, total = paginate(db, stmt, params)
    return to_json_dict(
        {
            "items": [_summary(db, ctx, r) for r in items],
            "total": total,
            "limit": params.limit,
            "offset": params.offset,
        }
    )


@router.post("/requisitions", status_code=status.HTTP_201_CREATED)
def create_requisition(
    body: ReqCreate, ctx: CanCreate, db: DbSession, response: Response, idempotency_key: IdemKey
) -> dict[str, Any]:
    def create() -> dict[str, Any]:
        req = service.create(
            db,
            ctx,
            project_id=body.project_id,
            needed_by=body.needed_by_date,
            delivery_location=body.delivery_location,
            justification=body.justification,
            notes=body.notes,
            lines=_lines_in(body.lines),
        )
        db.flush()
        return detail(db, ctx, req)

    result, replayed = run_idempotent(
        db, ctx, idempotency_key, "POST /requisitions", body.model_dump(mode="json"), create
    )
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result


@router.get("/requisitions/{req_id}")
def get_requisition(req_id: uuid.UUID, ctx: CanRead, db: DbSession) -> dict[str, Any]:
    return detail(db, ctx, service.load(db, ctx, req_id))


@router.patch("/requisitions/{req_id}")
def update_requisition(
    req_id: uuid.UUID, body: ReqUpdate, ctx: CanCreate, db: DbSession
) -> dict[str, Any]:
    req = service.load(db, ctx, req_id, for_update=True)
    changes = body.model_dump(exclude_unset=True, exclude={"version", "lines"})
    service.update(
        db,
        ctx,
        req,
        body.version,
        changes,
        _lines_in(body.lines) if body.lines is not None else None,
    )
    db.commit()
    return detail(db, ctx, req)


@router.post("/requisitions/{req_id}/submit")
def submit(req_id: uuid.UUID, body: VersionIn, ctx: CanCreate, db: DbSession) -> dict[str, Any]:
    req = service.load(db, ctx, req_id, for_update=True)
    service.submit(db, ctx, req, body.version)
    db.commit()
    return detail(db, ctx, req)


@router.post("/requisitions/{req_id}/request-information")
def request_information(
    req_id: uuid.UUID, body: MessageIn, ctx: CanReview, db: DbSession
) -> dict[str, Any]:
    req = service.load(db, ctx, req_id, for_update=True)
    service.request_information(db, ctx, req, body.version, body.message)
    db.commit()
    return detail(db, ctx, req)


@router.post("/requisitions/{req_id}/cancel")
def cancel(req_id: uuid.UUID, body: CancelIn, ctx: CanCreate, db: DbSession) -> dict[str, Any]:
    req = service.load(db, ctx, req_id, for_update=True)
    service.cancel(db, ctx, req, body.version, body.reason)
    db.commit()
    return detail(db, ctx, req)


# --- Sourcing -----------------------------------------------------------------------------------


@router.post("/requisitions/{req_id}/rfqs", status_code=status.HTTP_201_CREATED)
def create_rfq(req_id: uuid.UUID, body: RFQIn, ctx: CanSource, db: DbSession) -> dict[str, Any]:
    req = service.load(db, ctx, req_id, for_update=True)
    sourcing.create_rfq(db, ctx, req, body.vendor_ids, body.response_due_date, body.message)
    db.commit()
    return detail(db, ctx, req)


@router.post("/rfqs/{rfq_id}/send")
def send_rfq(rfq_id: uuid.UUID, ctx: CanSource, db: DbSession) -> dict[str, Any]:
    rfq = sourcing.load_rfq(db, ctx, rfq_id)
    sourcing.send_rfq(db, ctx, rfq)
    db.commit()
    return detail(db, ctx, service.load(db, ctx, rfq.requisition_id))


@router.post("/rfqs/{rfq_id}/cancel")
def cancel_rfq(rfq_id: uuid.UUID, ctx: CanSource, db: DbSession) -> dict[str, Any]:
    rfq = sourcing.load_rfq(db, ctx, rfq_id)
    sourcing.cancel_rfq(db, ctx, rfq)
    db.commit()
    return detail(db, ctx, service.load(db, ctx, rfq.requisition_id))


@router.post("/requisitions/{req_id}/quotations", status_code=status.HTTP_201_CREATED)
def add_quotation(
    req_id: uuid.UUID,
    body: QuoteIn,
    ctx: CanSource,
    db: DbSession,
    response: Response,
    idempotency_key: IdemKey,
) -> dict[str, Any]:
    def create() -> dict[str, Any]:
        req = service.load(db, ctx, req_id, for_update=True)
        header = body.model_dump(exclude={"vendor_id", "lines", "source_document_id"})
        sourcing.add_manual_quotation(
            db,
            ctx,
            req,
            vendor_id=body.vendor_id,
            header=header,
            lines=[ln.model_dump() for ln in body.lines],
            source_document_id=body.source_document_id,
        )
        db.flush()
        return detail(db, ctx, req)

    result, replayed = run_idempotent(
        db,
        ctx,
        idempotency_key,
        f"POST /requisitions/{req_id}/quotations",
        body.model_dump(mode="json"),
        create,
    )
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result


@router.post("/requisitions/{req_id}/quotations/from-document", status_code=status.HTTP_201_CREATED)
def quotation_from_document(
    req_id: uuid.UUID, body: QuoteFromDocIn, ctx: CanSource, db: DbSession
) -> dict[str, Any]:
    req = service.load(db, ctx, req_id, for_update=True)
    sourcing.quotation_from_document(db, ctx, req, body.document_id, body.vendor_id)
    db.commit()
    return detail(db, ctx, req)


@router.post("/quotations/{quotation_id}/lines/{line_id}/map")
def map_quote_line(
    quotation_id: uuid.UUID, line_id: uuid.UUID, body: MapLineIn, ctx: CanSource, db: DbSession
) -> dict[str, Any]:
    q = sourcing.load_quotation(db, ctx, quotation_id)
    sourcing.map_quote_line(db, ctx, q, line_id, body.requisition_line_item_id)
    db.commit()
    return detail(db, ctx, service.load(db, ctx, q.requisition_id))


@router.post("/requisitions/{req_id}/select-quotation")
def select_quotation(
    req_id: uuid.UUID, body: SelectIn, ctx: CanSource, db: DbSession
) -> dict[str, Any]:
    req = service.load(db, ctx, req_id, for_update=True)
    sourcing.select_quotation(db, ctx, req, body.quotation_id, body.reason)
    db.commit()
    return detail(db, ctx, req)


@router.post("/requisitions/{req_id}/convert")
def convert(req_id: uuid.UUID, body: VersionIn, ctx: CanSource, db: DbSession) -> dict[str, Any]:
    req = service.load(db, ctx, req_id, for_update=True)
    check_version(req.version, body.version)
    po = sourcing.convert_to_po(db, ctx, req)
    db.commit()
    return {**detail(db, ctx, req), "created_purchase_order_id": str(po.id)}
