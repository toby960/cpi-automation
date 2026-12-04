"""RFQs, quotations, comparison, human selection and conversion to a draft PO."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.money import line_total, quantize_amount
from app.core.sequences import next_number
from app.core.tenancy import OrgContext
from app.modules.audit.service import record_audit
from app.modules.documents import service as documents
from app.modules.documents.models import DocumentType, ProcessingStatus, ReviewStatus
from app.modules.invoices.service import resolve_vendor
from app.modules.materials.models import Material
from app.modules.notifications import service as notifications
from app.modules.organizations.models import Organization
from app.modules.projects.models import Project
from app.modules.purchase_orders import service as po_service
from app.modules.purchase_orders.models import PurchaseOrder
from app.modules.purchase_orders.schemas import POLineIn
from app.modules.requisitions import rules as req_rules
from app.modules.requisitions import service as reqs
from app.modules.requisitions.models import Requisition, RequisitionStatus
from app.modules.sourcing import compare
from app.modules.sourcing.models import (
    RFQ,
    Quotation,
    QuotationLine,
    QuotationStatus,
    RFQRecipient,
    RFQStatus,
)
from app.modules.vendors.models import Vendor, VendorStatus

R = RequisitionStatus
SOURCEABLE = (R.APPROVED, R.SOURCING)


class SourcingRuleError(AppError):
    status_code = 422
    code = "sourcing_rule_violation"


def _ensure_sourceable(req: Requisition) -> None:
    if req.status not in SOURCEABLE:
        raise req_rules.RequisitionTransitionError(
            f"A {req.status.value} requisition cannot be sourced; it must be approved first"
        )


# --- RFQs ---------------------------------------------------------------------------------------


def rfq_body(
    req: Requisition, project: Project, lines: list[Any], due: date | None, message: str | None
) -> str:
    rows = "\n".join(
        f"  {ln.line_number}. {ln.description}: {ln.quantity.normalize():f} {ln.unit_of_measure}"
        for ln in lines
    )
    return (
        f"Request for quotation {req.requisition_number}\n\n"
        f"Project: {project.name}\nDeliver to: {req.delivery_location or 'to be confirmed'}\n"
        f"Needed by: {req.needed_by_date or 'to be confirmed'}\n\nItems:\n{rows}\n\n"
        f"Please reply with unit prices, delivery lead time, payment terms and quote validity"
        f"{f' by {due}' if due else ''}.\n" + (f"\n{message}\n" if message else "")
    )


def create_rfq(
    db: Session,
    ctx: OrgContext,
    req: Requisition,
    vendor_ids: list[uuid.UUID],
    response_due_date: date | None,
    message: str | None,
) -> RFQ:
    _ensure_sourceable(req)
    vendors = list(
        db.scalars(
            select(Vendor).where(
                Vendor.organization_id == ctx.organization_id, Vendor.id.in_(vendor_ids)
            )
        )
    )
    if len(vendors) != len(set(vendor_ids)):
        raise NotFoundError("Vendor not found")
    bad = [
        v.display_name
        for v in vendors
        if v.status is not VendorStatus.ACTIVE or not v.approved_vendor
    ]
    if bad:
        raise SourcingRuleError(f"RFQs can only go to active, approved vendors: {bad}")
    no_email = [v.display_name for v in vendors if not v.contact_email]
    if no_email:
        raise SourcingRuleError(f"Vendors without a contact email: {no_email}")
    project = db.get_one(Project, req.project_id)
    rfq = RFQ(
        organization_id=ctx.organization_id,
        rfq_number=next_number(db, ctx.organization_id, "RFQ"),
        requisition_id=req.id,
        status=RFQStatus.DRAFT,
        response_due_date=response_due_date,
        subject=f"Request for quotation: {project.name} ({req.requisition_number})",
        message_body=rfq_body(req, project, reqs.lines_of(db, req), response_due_date, message),
        created_by_user_id=ctx.user_id,
    )
    db.add(rfq)
    db.flush()
    for v in vendors:
        db.add(
            RFQRecipient(
                organization_id=ctx.organization_id,
                rfq_id=rfq.id,
                vendor_id=v.id,
                contact_email=v.contact_email or "",
            )
        )
    db.flush()
    record_audit(
        db,
        ctx=ctx,
        action="rfq.drafted",
        entity_type="requisition",
        entity_id=req.id,
        after={"rfq": rfq.rfq_number, "vendors": [v.display_name for v in vendors]},
    )
    return rfq


def load_rfq(db: Session, ctx: OrgContext, rfq_id: uuid.UUID) -> RFQ:
    rfq = db.scalars(
        select(RFQ)
        .where(RFQ.organization_id == ctx.organization_id, RFQ.id == rfq_id)
        .with_for_update()
    ).one_or_none()
    if rfq is None:
        raise NotFoundError("RFQ not found")
    reqs.load(db, ctx, rfq.requisition_id)  # project access
    return rfq


def send_rfq(db: Session, ctx: OrgContext, rfq: RFQ) -> None:
    if rfq.status is not RFQStatus.DRAFT:
        raise ConflictError(
            "This RFQ has already been sent"
            if rfq.status is RFQStatus.SENT
            else f"This RFQ is {rfq.status.value} and cannot be sent"
        )
    req = reqs.load(db, ctx, rfq.requisition_id, for_update=True)
    _ensure_sourceable(req)
    for r in db.scalars(select(RFQRecipient).where(RFQRecipient.rfq_id == rfq.id)):
        comm = notifications.queue_email(
            db,
            organization_id=rfq.organization_id,
            recipient=r.contact_email,
            subject=rfq.subject,
            body=rfq.message_body,
            related_entity_type="rfq",
            related_entity_id=rfq.id,
        )
        r.communication_id, r.status = comm.id, "sent"
    rfq.status, rfq.sent_at = RFQStatus.SENT, datetime.now(UTC)
    reqs.mark_sourcing(db, ctx, req)
    record_audit(
        db,
        ctx=ctx,
        action="rfq.sent",
        entity_type="requisition",
        entity_id=req.id,
        after={"rfq": rfq.rfq_number},
    )


def cancel_rfq(db: Session, ctx: OrgContext, rfq: RFQ) -> None:
    """Discard a draft RFQ (nothing was sent to vendors)."""
    if rfq.status is not RFQStatus.DRAFT:
        raise ConflictError("Only a draft RFQ can be cancelled; this one was already sent")
    rfq.status = RFQStatus.CANCELLED
    record_audit(
        db,
        ctx=ctx,
        action="rfq.cancelled",
        entity_type="requisition",
        entity_id=rfq.requisition_id,
        after={"rfq": rfq.rfq_number},
    )


# --- Quotations ---------------------------------------------------------------------------------

TOTAL_TOLERANCE = Decimal("0.01")


def _req_lines(db: Session, req: Requisition) -> list[compare.ReqLine]:
    lines = reqs.lines_of(db, req)
    names = {
        m.id: m.name
        for m in db.scalars(
            select(Material).where(
                Material.id.in_({ln.material_id for ln in lines if ln.material_id})
            )
        )
    }
    return [
        compare.ReqLine(
            ln.id,
            ln.line_number,
            ln.description,
            ln.quantity,
            ln.unit_of_measure,
            names.get(ln.material_id) if ln.material_id else None,
        )
        for ln in lines
    ]


def quote_lines(db: Session, q: Quotation) -> list[QuotationLine]:
    return list(
        db.scalars(
            select(QuotationLine)
            .where(QuotationLine.quotation_id == q.id)
            .order_by(QuotationLine.line_number)
        )
    )


def add_quotation(
    db: Session,
    ctx: OrgContext,
    req: Requisition,
    *,
    vendor_id: uuid.UUID,
    header: dict[str, Any],
    lines: list[dict[str, Any]],
    source_document_id: uuid.UUID | None = None,
    extracted: dict[str, Any] | None = None,
) -> Quotation:
    _ensure_sourceable(req)
    vendor = db.scalars(
        select(Vendor).where(Vendor.organization_id == ctx.organization_id, Vendor.id == vendor_id)
    ).one_or_none()
    if vendor is None:
        raise NotFoundError("Vendor not found")
    if not lines:
        raise SourcingRuleError("A quotation needs at least one priced line")
    org_currency = db.get_one(Organization, ctx.organization_id).default_currency
    currency = (header.get("currency") or org_currency).upper()
    if currency != org_currency:
        # Multi-currency conversion is deferred (TRIAGE decision 10): refuse, never compare
        # amounts in different currencies as if they were the same (PROC-07).
        raise SourcingRuleError(
            f"The quote is in {currency}, but quotes are compared in the organization's "
            f"currency {org_currency}. Ask the vendor for a {org_currency} quote."
        )
    quote_number = header.get("quote_number")
    if quote_number and db.scalar(
        select(Quotation.id).where(
            Quotation.organization_id == ctx.organization_id,
            Quotation.requisition_id == req.id,
            Quotation.vendor_id == vendor_id,
            func.lower(Quotation.quote_number) == quote_number.strip().lower(),
        )
    ):
        raise ConflictError(
            f"Quote {quote_number} from {vendor.display_name} is already recorded on this "
            "requisition"
        )
    _validate_quote_values(header, lines)
    rfq_id = db.scalar(
        select(RFQRecipient.rfq_id)
        .join(RFQ, RFQ.id == RFQRecipient.rfq_id)
        .where(RFQ.requisition_id == req.id, RFQRecipient.vendor_id == vendor_id)
    )
    tax = header.get("tax_amount") or Decimal("0")
    shipping = header.get("shipping_amount") or Decimal("0")
    q = Quotation(
        organization_id=ctx.organization_id,
        requisition_id=req.id,
        rfq_id=rfq_id,
        vendor_id=vendor_id,
        quote_number=header.get("quote_number"),
        quote_date=header.get("quote_date"),
        valid_until=header.get("valid_until"),
        currency=currency,
        subtotal=Decimal("0"),
        tax_amount=tax,
        shipping_amount=shipping,
        total_amount=Decimal("0"),
        delivery_days=header.get("delivery_days"),
        payment_terms=header.get("payment_terms"),
        status=QuotationStatus.RECEIVED,
        source_document_id=source_document_id,
        extracted_data_json=extracted,
        notes=header.get("notes"),
        created_by_user_id=ctx.user_id,
    )
    db.add(q)
    db.flush()
    rows = []
    for n, ln in enumerate(lines, start=1):
        qty, price = Decimal(str(ln["quantity"])), Decimal(str(ln["unit_price"]))
        row = QuotationLine(
            organization_id=ctx.organization_id,
            quotation_id=q.id,
            line_number=n,
            requisition_line_item_id=ln.get("requisition_line_item_id"),
            description=ln["description"],
            quantity=qty,
            unit_of_measure=ln.get("unit_of_measure"),
            unit_price=price,
            line_total=line_total(qty, price),  # stated totals were checked above
            lead_time=ln.get("lead_time"),
        )
        db.add(row)
        rows.append(row)
    db.flush()
    _apply_mapping(db, req, rows)
    q.subtotal = quantize_amount(sum((r.line_total for r in rows), Decimal("0")))
    q.total_amount = quantize_amount(q.subtotal + tax + shipping)
    if rfq_id:
        for r in db.scalars(
            select(RFQRecipient).where(
                RFQRecipient.rfq_id == rfq_id, RFQRecipient.vendor_id == vendor_id
            )
        ):
            r.status = "responded"
    reqs.mark_sourcing(db, ctx, req)
    record_audit(
        db,
        ctx=ctx,
        action="quotation.received",
        entity_type="requisition",
        entity_id=req.id,
        after={
            "quotation_id": q.id,
            "vendor": vendor.display_name,
            "total": q.total_amount,
            "source_document_id": source_document_id,
        },
    )
    return q


def _validate_quote_values(header: dict[str, Any], lines: list[dict[str, Any]]) -> None:
    """Domain checks shared by manual entry and document intake (PROC-03, PROC-07).

    Quantities must be positive, prices and amounts non-negative, stated line totals must
    equal quantity x unit price, and a stated header total must equal lines + tax +
    shipping (within one cent). The stored total is always the computed one."""
    problems: list[str] = []
    subtotal = Decimal("0")
    for n, ln in enumerate(lines, start=1):
        try:
            qty, price = Decimal(str(ln["quantity"])), Decimal(str(ln["unit_price"]))
        except (InvalidOperation, KeyError):
            problems.append(f"Line {n}: quantity and unit price must be numbers")
            continue
        if qty <= 0:
            problems.append(f"Line {n}: quantity must be greater than zero")
        if price <= 0:
            # A zero price would be "recommended" as cheapest (VER-01); leave free items out.
            problems.append(f"Line {n}: unit price must be greater than zero")
        computed = line_total(qty, price)
        stated = ln.get("line_total")
        if stated is not None and abs(Decimal(str(stated)) - computed) > TOTAL_TOLERANCE:
            problems.append(
                f"Line {n}: line total {stated} does not equal {qty.normalize():f} x "
                f"{price.normalize():f} = {computed}"
            )
        subtotal += computed
    tax = header.get("tax_amount") or Decimal("0")
    shipping = header.get("shipping_amount") or Decimal("0")
    for name, value in (("tax", tax), ("shipping", shipping)):
        if value < 0:
            problems.append(f"The {name} amount cannot be negative")
    quote_date, valid_until = header.get("quote_date"), header.get("valid_until")
    if quote_date and valid_until and valid_until < quote_date:
        problems.append("The quote's valid-until date is before its quote date")
    stated_total = header.get("total_amount")
    expected = quantize_amount(subtotal + tax + shipping)
    if stated_total is not None and abs(Decimal(str(stated_total)) - expected) > TOTAL_TOLERANCE:
        problems.append(
            f"The quote total {stated_total} does not equal lines + tax + shipping ({expected})"
        )
    if problems:
        raise SourcingRuleError(
            "The quotation has invalid values: " + "; ".join(problems),
            details={"problems": problems},
        )


def add_manual_quotation(
    db: Session,
    ctx: OrgContext,
    req: Requisition,
    *,
    vendor_id: uuid.UUID,
    header: dict[str, Any],
    lines: list[dict[str, Any]],
    source_document_id: uuid.UUID | None,
) -> Quotation:
    """A quotation keyed in by procurement, optionally citing the quotation document it was
    read from. This keeps sourcing moving when a document's extraction is unusable or waits
    for AP review (PROC-09); the human-entered values are validated like any other quote."""
    doc = None
    if source_document_id is not None:
        doc = _usable_quote_document(db, ctx, source_document_id)
    q = add_quotation(
        db,
        ctx,
        req,
        vendor_id=vendor_id,
        header=header,
        lines=lines,
        source_document_id=source_document_id,
    )
    if doc is not None:
        doc.related_entity_type, doc.related_entity_id = "quotation", q.id
        record_audit(
            db,
            ctx=ctx,
            action="quotation.entered_from_document",
            entity_type="requisition",
            entity_id=req.id,
            after={"quotation_id": q.id, "source_document_id": doc.id},
        )
    return q


def _usable_quote_document(db: Session, ctx: OrgContext, document_id: uuid.UUID) -> Any:
    doc = documents.get_visible(db, ctx, document_id, for_update=True)
    if doc.document_type is not DocumentType.QUOTATION:
        raise SourcingRuleError("Only quotation documents can become quotations")
    if db.scalar(
        select(Quotation.id).where(
            Quotation.organization_id == ctx.organization_id, Quotation.source_document_id == doc.id
        )
    ):
        raise ConflictError("A quotation already exists for this document")
    return doc


def _apply_mapping(db: Session, req: Requisition, rows: list[QuotationLine]) -> None:
    mapping = compare.map_lines(
        _req_lines(db, req),
        [
            compare.QuoteLine(
                r.id,
                r.description,
                r.quantity,
                r.unit_of_measure,
                r.unit_price,
                r.requisition_line_item_id,
            )
            for r in rows
        ],
    )
    for r in rows:
        r.requisition_line_item_id, r.mapping = mapping[r.id]
    db.flush()


def quotation_from_document(
    db: Session,
    ctx: OrgContext,
    req: Requisition,
    document_id: uuid.UUID,
    vendor_id: uuid.UUID | None,
) -> Quotation:
    doc = _usable_quote_document(db, ctx, document_id)
    if doc.processing_status not in (ProcessingStatus.COMPLETED, ProcessingStatus.EXTRACTED):
        raise SourcingRuleError(
            f"The document's extraction is {doc.processing_status.value.replace('_', ' ')}. "
            "An AP specialist or finance controller can review it, or enter the quotation "
            "manually with this document as its source.",
            details={"processing_status": doc.processing_status.value},
        )
    ext = documents.latest_extraction(db, doc.id)
    if ext is None or ext.extracted_json is None or ext.review_status is ReviewStatus.REJECTED:
        raise SourcingRuleError(
            "The document has no usable extraction; enter the quotation manually with this "
            "document as its source."
        )
    data = ext.extracted_json
    vendor = None
    if vendor_id is None:
        vendor = resolve_vendor(db, ctx.organization_id, data.get("vendor_name"))
        if vendor is None:
            raise SourcingRuleError(
                f"Vendor '{data.get('vendor_name')}' not recognised; choose the vendor"
            )
    lines = [
        {
            "description": li.get("description") or "(no description)",
            "quantity": li.get("quantity") or "0",
            "unit_price": li.get("unit_price") or "0",
            "unit_of_measure": li.get("unit_of_measure"),
            "line_total": Decimal(li["line_total"]) if li.get("line_total") else None,
            "lead_time": li.get("lead_time"),
        }
        for li in data.get("line_items") or []
    ]

    def d(key: str) -> Decimal | None:
        return Decimal(str(data[key])) if data.get(key) not in (None, "") else None

    header = {
        "quote_number": data.get("quote_number"),
        "quote_date": date.fromisoformat(data["quote_date"]) if data.get("quote_date") else None,
        "valid_until": date.fromisoformat(data["valid_until"]) if data.get("valid_until") else None,
        "currency": data.get("currency"),
        "tax_amount": d("tax_amount"),
        "shipping_amount": d("shipping_amount"),
        "total_amount": d("total_amount"),
        "delivery_days": data.get("delivery_days"),
        "payment_terms": data.get("payment_terms"),
    }
    q = add_quotation(
        db,
        ctx,
        req,
        vendor_id=vendor_id or vendor.id,  # type: ignore[union-attr]
        header=header,
        lines=lines,
        source_document_id=doc.id,
        extracted=data,
    )
    doc.related_entity_type, doc.related_entity_id = "quotation", q.id
    return q


def map_quote_line(
    db: Session, ctx: OrgContext, q: Quotation, line_id: uuid.UUID, req_line_id: uuid.UUID | None
) -> None:
    req = reqs.load(db, ctx, q.requisition_id)
    _ensure_sourceable(req)
    line = next((ln for ln in quote_lines(db, q) if ln.id == line_id), None)
    if line is None:
        raise NotFoundError("Quotation line not found")
    if req_line_id and req_line_id not in {r.id for r in reqs.lines_of(db, req)}:
        raise NotFoundError("Requisition line not found")
    before = line.requisition_line_item_id
    line.requisition_line_item_id = req_line_id
    line.mapping = "confirmed" if req_line_id else "unmatched"
    record_audit(
        db,
        ctx=ctx,
        action="quotation.line_mapped",
        entity_type="requisition",
        entity_id=req.id,
        before={"requisition_line": before},
        after={"quotation_line": line.id, "requisition_line": req_line_id},
    )


def load_quotation(db: Session, ctx: OrgContext, quotation_id: uuid.UUID) -> Quotation:
    q = db.scalars(
        select(Quotation).where(
            Quotation.organization_id == ctx.organization_id, Quotation.id == quotation_id
        )
    ).one_or_none()
    if q is None:
        raise NotFoundError("Quotation not found")
    reqs.load(db, ctx, q.requisition_id)
    return q


def comparison(db: Session, req: Requisition, today: date | None = None) -> compare.Comparison:
    quotes = list(
        db.scalars(
            select(Quotation)
            .where(
                Quotation.organization_id == req.organization_id, Quotation.requisition_id == req.id
            )
            .order_by(Quotation.created_at)
        )
    )
    vendors = {
        v.id: v
        for v in db.scalars(select(Vendor).where(Vendor.id.in_({q.vendor_id for q in quotes})))
    }
    facts = [
        compare.QuoteFacts(
            q.id,
            vendors[q.vendor_id].display_name,
            vendors[q.vendor_id].status is VendorStatus.ACTIVE
            and vendors[q.vendor_id].approved_vendor,
            q.quote_date,
            q.valid_until,
            q.delivery_days,
            q.payment_terms,
            q.tax_amount,
            q.shipping_amount,
            q.status.value,
            [
                compare.QuoteLine(
                    ln.id,
                    ln.description,
                    ln.quantity,
                    ln.unit_of_measure,
                    ln.unit_price,
                    ln.requisition_line_item_id,
                )
                for ln in quote_lines(db, q)
            ],
        )
        for q in quotes
    ]
    return compare.compare(
        _req_lines(db, req), req.needed_by_date, facts, today or datetime.now(UTC).date()
    )


def select_quotation(
    db: Session, ctx: OrgContext, req: Requisition, quotation_id: uuid.UUID, reason: str | None
) -> Quotation:
    """The human decision. Deviating from the recommendation requires a reason."""
    _ensure_sourceable(req)
    q = load_quotation(db, ctx, quotation_id)
    if q.requisition_id != req.id:
        raise NotFoundError("Quotation not found")
    previous = req.selected_quotation_id
    if previous == q.id:
        raise ConflictError("This quote is already selected")
    has_reason = bool(reason and reason.strip())
    if previous is not None:
        # Changing the selection before conversion (PROC-08): it needs a reason, and the
        # statuses set by the earlier selection are undone before re-evaluating.
        if not has_reason:
            raise SourcingRuleError("Changing the selected quote needs a reason")
        for other in db.scalars(select(Quotation).where(Quotation.requisition_id == req.id)):
            if other.status in (QuotationStatus.ACCEPTED, QuotationStatus.REJECTED):
                other.status = QuotationStatus.RECEIVED
        db.flush()
    result = comparison(db, req)
    evaluation = next(e for e in result.evaluations if e.quotation_id == q.id)
    if not evaluation.eligible:
        why = "; ".join(evaluation.issues) or f"the quote is {q.status.value}"
        raise SourcingRuleError(f"This quote cannot be selected: {why}")
    if result.recommended_id != q.id and not has_reason:
        raise SourcingRuleError("Selecting a quote other than the recommendation needs a reason")
    for other in db.scalars(select(Quotation).where(Quotation.requisition_id == req.id)):
        if other.id == q.id:
            other.status = QuotationStatus.ACCEPTED
        elif other.status in (
            QuotationStatus.RECEIVED,
            QuotationStatus.UNDER_REVIEW,
            QuotationStatus.ACCEPTED,
        ):
            other.status = QuotationStatus.REJECTED
    req.selected_quotation_id = q.id
    req.version += 1
    record_audit(
        db,
        ctx=ctx,
        action="quotation.selection_changed" if previous else "quotation.selected",
        entity_type="requisition",
        entity_id=req.id,
        before={"quotation_id": previous} if previous else None,
        after={
            "quotation_id": q.id,
            "comparable_total": evaluation.comparable_total,
            "recommended_quotation_id": result.recommended_id,
            "followed_recommendation": result.recommended_id == q.id,
        },
        reason=reason,
    )
    return q


def convert_to_po(db: Session, ctx: OrgContext, req: Requisition) -> PurchaseOrder:
    """Create a *draft* PO from the selected quote. It still needs PO approval."""
    _ensure_sourceable(req)
    if req.selected_quotation_id is None:
        raise SourcingRuleError("Select a quotation first")
    q = load_quotation(db, ctx, req.selected_quotation_id)
    by_req = {
        ln.requisition_line_item_id: ln for ln in quote_lines(db, q) if ln.requisition_line_item_id
    }
    req_lines = reqs.lines_of(db, req)
    missing = [ln.line_number for ln in req_lines if ln.id not in by_req]
    if missing:
        raise SourcingRuleError(f"The selected quote does not price lines {missing}")
    po_lines = [
        POLineIn(
            material_id=ln.material_id,
            description=ln.description,
            quantity_ordered=ln.quantity,
            unit_of_measure=ln.unit_of_measure,
            unit_price=by_req[ln.id].unit_price,
            cost_code_id=ln.cost_code_id,
            expected_delivery_date=req.needed_by_date,
            notes=f"From {req.requisition_number} line {ln.line_number}",
        )
        for ln in req_lines
    ]
    eta = (
        datetime.now(UTC).date() + timedelta(days=q.delivery_days)
        if q.delivery_days is not None
        else req.needed_by_date
    )
    po = po_service.create(
        db,
        ctx,
        project_id=req.project_id,
        vendor_id=q.vendor_id,
        order_date=None,
        header={
            "expected_delivery_date": eta,
            "delivery_address": req.delivery_location,
            "payment_terms": q.payment_terms,
            "tax_amount": q.tax_amount,
            "shipping_amount": q.shipping_amount,
            "notes": f"Created from {req.requisition_number}, quote {q.quote_number or q.id}",
        },
        lines_in=po_lines,
    )
    po.requisition_id, po.selected_quotation_id = req.id, q.id
    for po_line, req_line in zip(po_service.lines_of(db, po), req_lines, strict=True):
        po_line.requisition_line_item_id = req_line.id
    req.purchase_order_id = po.id
    req_rules.ensure_transition(req.status, R.CONVERTED)
    req.status = R.CONVERTED
    req.version += 1
    record_audit(
        db,
        ctx=ctx,
        action="requisition.converted",
        entity_type="requisition",
        entity_id=req.id,
        after={"purchase_order_id": po.id, "po_number": po.po_number, "quotation_id": q.id},
    )
    return po
