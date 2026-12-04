from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import Field, StringConstraints
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.crud import check_version, escape_like
from app.core.database import get_db
from app.core.errors import ConflictError, NotFoundError
from app.core.money import AmountField, CurrencyField, UnitDecimalField
from app.core.pagination import Page, PageParams, apply_sort, page_params, paginate
from app.core.permissions import Permission
from app.core.schemas import RequestModel, ResponseModel
from app.core.tenancy import OrgContext
from app.modules.approvals import service as approvals
from app.modules.approvals.dependencies import require_audited_decision
from app.modules.approvals.models import ApprovalEntity
from app.modules.auth.dependencies import require
from app.modules.exceptions import service as exceptions
from app.modules.exceptions.models import ExceptionStatus
from app.modules.exceptions.router import ExceptionOut
from app.modules.exceptions.router import present as present_exceptions
from app.modules.invoices import service
from app.modules.invoices.models import Invoice, InvoiceStatus, MatchStatus, MatchType
from app.modules.projects.models import Project
from app.modules.purchase_orders.models import PurchaseOrder, PurchaseOrderLine
from app.modules.vendors.models import Vendor

router = APIRouter(prefix="/invoices", tags=["invoices"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.INVOICES_READ))]
CanManage = Annotated[OrgContext, Depends(require(Permission.INVOICES_MANAGE))]
ZERO = Decimal("0")
Text200 = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


class InvoiceLineIn(RequestModel):
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    quantity: UnitDecimalField
    unit_price: UnitDecimalField
    unit_of_measure: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] | None
    ) = None
    line_total: AmountField | None = None
    purchase_order_line_id: uuid.UUID | None = None
    material_id: uuid.UUID | None = None


class InvoiceCreate(RequestModel):
    invoice_number: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    vendor_id: uuid.UUID | None = None
    purchase_order_id: uuid.UUID | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    currency: CurrencyField = "USD"
    tax_amount: AmountField = ZERO
    shipping_amount: AmountField = ZERO
    discount_amount: AmountField = ZERO
    total_amount: AmountField
    lines: list[InvoiceLineIn] = Field(min_length=1, max_length=500)
    # Optional link to an uploaded invoice document that has no invoice yet (INV-04).
    source_document_id: uuid.UUID | None = None


class FromDocument(RequestModel):
    document_id: uuid.UUID


class InvoiceUpdate(RequestModel):
    version: int
    invoice_number: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
        | None
    ) = None
    vendor_id: uuid.UUID | None = None
    purchase_order_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    currency: CurrencyField | None = None
    subtotal: AmountField | None = None
    tax_amount: AmountField | None = None
    shipping_amount: AmountField | None = None
    discount_amount: AmountField | None = None
    total_amount: AmountField | None = None
    lines: list[InvoiceLineIn] | None = Field(default=None, min_length=1, max_length=500)


class VersionIn(RequestModel):
    version: int


class RejectIn(RequestModel):
    version: int
    reason: Reason


class InvoiceLineOut(ResponseModel):
    id: uuid.UUID
    line_number: int
    description: str
    quantity: UnitDecimalField
    unit_of_measure: str | None
    unit_price: UnitDecimalField
    line_total: AmountField
    purchase_order_line_id: uuid.UUID | None
    po_line_number: int | None
    material_id: uuid.UUID | None


class MatchOut(ResponseModel):
    id: uuid.UUID
    match_type: MatchType
    status: MatchStatus
    total_variance: AmountField
    tolerance_policy_version: str
    line_results: list[dict[str, Any]]
    findings: list[dict[str, Any]]
    evaluated_at: datetime


class InvoiceSummaryOut(ResponseModel):
    id: uuid.UUID
    invoice_number: str
    status: InvoiceStatus
    vendor_id: uuid.UUID | None
    vendor_name: str | None
    purchase_order_id: uuid.UUID | None
    po_number: str | None
    project_id: uuid.UUID | None
    project_label: str | None
    invoice_date: date | None
    due_date: date | None
    currency: str
    total_amount: AmountField
    open_exceptions: int
    version: int
    created_at: datetime


class InvoiceDetailOut(InvoiceSummaryOut):
    vendor_name_extracted: str | None
    purchase_order_number_extracted: str | None
    source_document_id: uuid.UUID | None
    subtotal: AmountField
    tax_amount: AmountField
    shipping_amount: AmountField
    discount_amount: AmountField
    status_reason: str | None
    non_po_confirmed: bool
    duplicate_of_invoice_id: uuid.UUID | None
    external_accounting_id: str | None
    lines: list[InvoiceLineOut]
    match: MatchOut | None
    exceptions: list[ExceptionOut]
    po_lines: list[dict[str, Any]]
    approval: dict[str, Any] | None


def _summaries(db: Session, invoices: list[Invoice]) -> list[InvoiceSummaryOut]:
    if not invoices:
        return []
    vendors = {
        v.id: v.display_name
        for v in db.scalars(
            select(Vendor).where(Vendor.id.in_({i.vendor_id for i in invoices if i.vendor_id}))
        )
    }
    pos = {
        p.id: p.po_number
        for p in db.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.id.in_({i.purchase_order_id for i in invoices if i.purchase_order_id})
            )
        )
    }
    projects = {
        p.id: f"{p.project_code} · {p.name}"
        for p in db.scalars(
            select(Project).where(Project.id.in_({i.project_id for i in invoices if i.project_id}))
        )
    }
    out = []
    for inv in invoices:
        open_count = sum(
            1
            for e in exceptions.for_entity(db, inv.organization_id, "invoice", inv.id)
            if e.status
            in (ExceptionStatus.OPEN, ExceptionStatus.ASSIGNED, ExceptionStatus.WAITING_EXTERNAL)
        )
        out.append(
            InvoiceSummaryOut(
                id=inv.id,
                invoice_number=inv.invoice_number,
                status=inv.status,
                vendor_id=inv.vendor_id,
                vendor_name=vendors.get(inv.vendor_id)
                if inv.vendor_id
                else inv.vendor_name_extracted,
                purchase_order_id=inv.purchase_order_id,
                po_number=pos.get(inv.purchase_order_id) if inv.purchase_order_id else None,
                project_id=inv.project_id,
                project_label=projects.get(inv.project_id) if inv.project_id else None,
                invoice_date=inv.invoice_date,
                due_date=inv.due_date,
                currency=inv.currency,
                total_amount=inv.total_amount,
                open_exceptions=open_count,
                version=inv.version,
                created_at=inv.created_at,
            )
        )
    return out


def _approval(db: Session, ctx: OrgContext, inv: Invoice) -> dict[str, Any] | None:
    history = approvals.requests_for(db, inv.organization_id, ApprovalEntity.INVOICE, inv.id)
    if not history:
        return None
    latest = history[-1]
    state = approvals.state_for(db, ctx, latest)
    return {
        **approvals.summary(db, latest),
        "can_decide": state.check.allowed,
        "reason": state.check.reason,
        "remaining_steps": state.check.remaining,
        "previous_requests": len(history) - 1,
    }


def detail(db: Session, ctx: OrgContext, inv: Invoice) -> InvoiceDetailOut:
    summary = _summaries(db, [inv])[0]
    lines = service.lines_of(db, inv)
    po_lines: list[PurchaseOrderLine] = []
    if inv.purchase_order_id:
        po_lines = list(
            db.scalars(
                select(PurchaseOrderLine)
                .where(PurchaseOrderLine.purchase_order_id == inv.purchase_order_id)
                .order_by(PurchaseOrderLine.line_number)
            )
        )
    po_numbers = {pl.id: pl.line_number for pl in po_lines}
    m = service.latest_match(db, inv)
    return InvoiceDetailOut(
        **summary.model_dump(),
        vendor_name_extracted=inv.vendor_name_extracted,
        purchase_order_number_extracted=inv.purchase_order_number_extracted,
        source_document_id=inv.source_document_id,
        subtotal=inv.subtotal,
        tax_amount=inv.tax_amount,
        shipping_amount=inv.shipping_amount,
        discount_amount=inv.discount_amount,
        status_reason=inv.status_reason,
        non_po_confirmed=inv.non_po_confirmed,
        duplicate_of_invoice_id=inv.duplicate_of_invoice_id,
        external_accounting_id=inv.external_accounting_id,
        lines=[
            InvoiceLineOut(
                id=ln.id,
                line_number=ln.line_number,
                description=ln.description,
                quantity=ln.quantity,
                unit_of_measure=ln.unit_of_measure,
                unit_price=ln.unit_price,
                line_total=ln.line_total,
                purchase_order_line_id=ln.purchase_order_line_id,
                po_line_number=po_numbers.get(ln.purchase_order_line_id)
                if ln.purchase_order_line_id
                else None,
                material_id=ln.material_id,
            )
            for ln in lines
        ],
        match=MatchOut(
            id=m.id,
            match_type=m.match_type,
            status=m.status,
            total_variance=m.total_variance,
            tolerance_policy_version=m.tolerance_policy_version,
            line_results=m.quantity_variance_json,
            findings=m.price_variance_json,
            evaluated_at=m.evaluated_at,
        )
        if m
        else None,
        exceptions=present_exceptions(
            db, ctx, exceptions.for_entity(db, inv.organization_id, "invoice", inv.id)
        ),
        approval=_approval(db, ctx, inv),
        po_lines=[
            {"id": str(pl.id), "line_number": pl.line_number, "description": pl.description}
            for pl in po_lines
        ],
    )


@router.get("", response_model=Page[InvoiceSummaryOut])
def list_invoices(
    ctx: CanRead,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Query(max_length=100)] = None,
    invoice_status: Annotated[InvoiceStatus | None, Query(alias="status")] = None,
    vendor_id: uuid.UUID | None = None,
    purchase_order_id: uuid.UUID | None = None,
) -> Page[InvoiceSummaryOut]:
    stmt = select(Invoice).where(Invoice.organization_id == ctx.organization_id)
    if ctx.is_project_scoped:
        stmt = stmt.where(Invoice.project_id.in_(ctx.project_ids))
    if q:
        term = f"%{escape_like(q)}%"
        stmt = stmt.where(
            or_(Invoice.invoice_number.ilike(term), Invoice.vendor_name_extracted.ilike(term))
        )
    if invoice_status:
        stmt = stmt.where(Invoice.status == invoice_status)
    if vendor_id:
        stmt = stmt.where(Invoice.vendor_id == vendor_id)
    if purchase_order_id:
        stmt = stmt.where(Invoice.purchase_order_id == purchase_order_id)
    stmt = apply_sort(
        stmt,
        params.sort,
        {
            "invoice_date": Invoice.invoice_date,
            "due_date": Invoice.due_date,
            "total_amount": Invoice.total_amount,
            "created_at": Invoice.created_at,
        },
        [Invoice.created_at.desc(), Invoice.id],
    )
    items, total = paginate(db, stmt, params)
    return Page(items=_summaries(db, items), total=total, limit=params.limit, offset=params.offset)


def _lines(lines: list[InvoiceLineIn]) -> list[service.LineIn]:
    return [service.LineIn(**ln.model_dump()) for ln in lines]


@router.post("", response_model=InvoiceDetailOut, status_code=status.HTTP_201_CREATED)
def create_invoice(body: InvoiceCreate, ctx: CanManage, db: DbSession) -> InvoiceDetailOut:
    vendor_name = None
    if body.vendor_id:
        vendor = db.scalars(
            select(Vendor).where(
                Vendor.organization_id == ctx.organization_id, Vendor.id == body.vendor_id
            )
        ).one_or_none()
        if vendor is None:
            raise NotFoundError("Vendor not found")
        vendor_name = vendor.display_name
    header = service.HeaderIn(
        invoice_number=body.invoice_number,
        vendor_id=body.vendor_id,
        vendor_name_extracted=vendor_name,
        purchase_order_id=body.purchase_order_id,
        purchase_order_number_extracted=None,
        invoice_date=body.invoice_date,
        due_date=body.due_date,
        currency=body.currency,
        subtotal=None,
        tax_amount=body.tax_amount,
        shipping_amount=body.shipping_amount,
        discount_amount=body.discount_amount,
        total_amount=body.total_amount,
    )
    inv = service.create_manual(db, ctx, header, _lines(body.lines), body.source_document_id)
    db.commit()
    return detail(db, ctx, inv)


@router.post("/from-document", response_model=InvoiceDetailOut, status_code=status.HTTP_201_CREATED)
def create_from_document(body: FromDocument, ctx: CanManage, db: DbSession) -> InvoiceDetailOut:
    inv = service.create_from_document(db, ctx, body.document_id)
    db.commit()
    return detail(db, ctx, inv)


@router.get("/{invoice_id}", response_model=InvoiceDetailOut)
def get_invoice(invoice_id: uuid.UUID, ctx: CanRead, db: DbSession) -> InvoiceDetailOut:
    return detail(db, ctx, service.load_invoice(db, ctx, invoice_id))


@router.patch("/{invoice_id}", response_model=InvoiceDetailOut)
def update_invoice(
    invoice_id: uuid.UUID, body: InvoiceUpdate, ctx: CanManage, db: DbSession
) -> InvoiceDetailOut:
    changes = body.model_dump(exclude_unset=True, exclude={"version", "lines"})
    inv = service.lock_invoice(db, ctx, invoice_id, (changes.get("purchase_order_id"),))
    for required in (
        "invoice_number",
        "currency",
        "subtotal",
        "total_amount",
        "tax_amount",
        "shipping_amount",
        "discount_amount",
    ):
        if required in changes and changes[required] is None:
            changes.pop(required)
    service.update(
        db, ctx, inv, body.version, changes, _lines(body.lines) if body.lines is not None else None
    )
    db.commit()
    return detail(db, ctx, inv)


@router.post("/{invoice_id}/match", response_model=InvoiceDetailOut)
def rematch(
    invoice_id: uuid.UUID, body: VersionIn, ctx: CanManage, db: DbSession
) -> InvoiceDetailOut:
    inv = service.lock_invoice(db, ctx, invoice_id)
    check_version(inv.version, body.version)
    service.match(db, ctx, inv)
    db.commit()
    return detail(db, ctx, inv)


@router.post("/{invoice_id}/reject", response_model=InvoiceDetailOut)
def reject_invoice(
    invoice_id: uuid.UUID, body: RejectIn, ctx: CanManage, db: DbSession
) -> InvoiceDetailOut:
    inv = service.lock_invoice(db, ctx, invoice_id)
    service.reject(db, ctx, inv, body.version, body.reason)
    db.commit()
    return detail(db, ctx, inv)


class ApproveIn(RequestModel):
    decision: str = Field(pattern="^(approve|reject)$")
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


@router.post("/{invoice_id}/approve", response_model=InvoiceDetailOut)
def approve_invoice(
    invoice_id: uuid.UUID,
    body: ApproveIn,
    ctx: Annotated[
        OrgContext,
        Depends(
            require_audited_decision(
                Permission.APPROVALS_DECIDE, ApprovalEntity.INVOICE, "invoice_id"
            )
        ),
    ],
    db: DbSession,
) -> InvoiceDetailOut:
    """Record an approval decision on the invoice's active approval request."""
    inv = service.lock_invoice(db, ctx, invoice_id)
    request = approvals.active_request(db, inv.organization_id, ApprovalEntity.INVOICE, inv.id)
    if request is None:
        raise ConflictError("This invoice is not awaiting approval")
    if body.decision == "approve":
        problems = service.unresolved_findings(db, inv)
        if problems:
            # Facts changed since the request opened (e.g. a delivery was reversed):
            # record the new match (which cancels the approval) and refuse (INV-03).
            service.match(db, ctx, inv)
            db.commit()
            raise ConflictError(
                "This invoice no longer passes matching; it was re-checked and its approval "
                "request was cancelled. Resolve the new exceptions first.",
                details={"findings": sorted({f.type for f in problems})},
            )
    approvals.decide(db, ctx, request, body.decision, body.comment)
    db.commit()
    return detail(db, ctx, inv)
