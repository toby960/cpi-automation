"""Invoice intake and matching use cases (CLAUDE.md §5.1, §5.5).

Vendor and PO are resolved only by deterministic, exact rules; anything else
becomes an exception for a person. Matching never changes money amounts.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.crud import check_version
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.money import line_total as compute_line_total
from app.core.money import quantize_amount, to_json_safe
from app.core.tenancy import OrgContext
from app.modules.approvals import service as approvals
from app.modules.approvals.models import ApprovalEntity, ApprovalRequest
from app.modules.audit.models import AuditLog
from app.modules.audit.service import record_audit
from app.modules.documents import service as documents
from app.modules.documents.models import (
    DocumentType,
    ProcessingStatus,
    ReviewStatus,
)
from app.modules.exceptions import service as exceptions
from app.modules.exceptions.models import OPEN_STATUSES, ExceptionStatus
from app.modules.invoices.models import (
    BILLABLE_STATUSES,
    EDITABLE_STATUSES,
    Invoice,
    InvoiceLine,
    InvoiceMatch,
    InvoiceStatus,
    MatchStatus,
    MatchType,
)
from app.modules.matching import engine
from app.modules.materials.models import Material
from app.modules.organizations.models import Organization
from app.modules.projects.access import can_access_project
from app.modules.projects.models import Project
from app.modules.purchase_orders import service as po_service
from app.modules.purchase_orders.models import PurchaseOrder
from app.modules.receiving.models import DeliveryLine, DeliveryRecord, DeliveryStatus
from app.modules.vendors.models import Vendor, VendorStatus

ZERO = Decimal("0")
# Column limits: Numeric(18, 2) amounts and Numeric(18, 4) quantities/prices.
MAX_AMOUNT = Decimal("1e16")
MAX_UNIT_VALUE = Decimal("1e14")
# Invoices that are already a committed claim on the PO, whenever they arrived.
COMMITTED_STATUSES = (
    InvoiceStatus.APPROVED,
    InvoiceStatus.READY_FOR_EXPORT,
    InvoiceStatus.EXPORTED,
)
_SUFFIXES = re.compile(r"\b(llc|inc|incorporated|co|corp|corporation|ltd|company|fictional)\b")


class InvoiceRuleError(AppError):
    status_code = 422
    code = "business_rule_violation"


@dataclass(frozen=True)
class LineIn:
    description: str
    quantity: Decimal
    unit_price: Decimal
    unit_of_measure: str | None = None
    line_total: Decimal | None = None  # as printed; computed if absent
    purchase_order_line_id: uuid.UUID | None = None
    material_id: uuid.UUID | None = None
    cost_code_id: uuid.UUID | None = None


@dataclass(frozen=True)
class HeaderIn:
    invoice_number: str
    vendor_id: uuid.UUID | None
    vendor_name_extracted: str | None
    purchase_order_id: uuid.UUID | None
    purchase_order_number_extracted: str | None
    invoice_date: date | None
    due_date: date | None
    currency: str
    subtotal: Decimal | None
    tax_amount: Decimal
    shipping_amount: Decimal
    discount_amount: Decimal
    total_amount: Decimal


# --- Lookup helpers -------------------------------------------------------------------------


def _norm_vendor(name: str | None) -> str:
    return " ".join(_SUFFIXES.sub(" ", engine.normalize_text(name)).split())


def resolve_vendor(db: Session, org_id: uuid.UUID, name: str | None) -> Vendor | None:
    """Exact normalized name match against active vendors; ambiguity -> None."""
    target = _norm_vendor(name)
    if not target:
        return None
    candidates = [
        v
        for v in db.scalars(
            select(Vendor).where(
                Vendor.organization_id == org_id, Vendor.status == VendorStatus.ACTIVE
            )
        )
        if target in (_norm_vendor(v.display_name), _norm_vendor(v.legal_name))
    ]
    return candidates[0] if len(candidates) == 1 else None


def resolve_po(db: Session, org_id: uuid.UUID, number: str | None) -> PurchaseOrder | None:
    if not number or not number.strip():
        return None
    return db.scalars(
        select(PurchaseOrder).where(
            PurchaseOrder.organization_id == org_id,
            func.upper(PurchaseOrder.po_number) == number.strip().upper(),
        )
    ).one_or_none()


def load_invoice(
    db: Session, ctx: OrgContext, invoice_id: uuid.UUID, *, for_update: bool = False
) -> Invoice:
    stmt = select(Invoice).where(
        Invoice.organization_id == ctx.organization_id, Invoice.id == invoice_id
    )
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    inv = db.scalars(stmt).one_or_none()
    if inv is None or (
        ctx.is_project_scoped
        and (inv.project_id is None or not can_access_project(ctx, inv.project_id))
    ):
        raise NotFoundError("Invoice not found")
    return inv


def lock_po(db: Session, org_id: uuid.UUID, po_id: uuid.UUID) -> PurchaseOrder | None:
    """Row-lock a PO for the read-check-write of cumulative billing (INV-01, decision 8).

    Every invoice change that affects billing on a PO takes this lock *before* any
    invoice row lock, so invoices of one PO are matched one after another."""
    return db.scalars(
        select(PurchaseOrder)
        .where(PurchaseOrder.organization_id == org_id, PurchaseOrder.id == po_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()


def lock_invoice(
    db: Session,
    ctx: OrgContext,
    invoice_id: uuid.UUID,
    extra_po_ids: tuple[uuid.UUID | None, ...] = (),
) -> Invoice:
    """Lock order PO(s) -> invoice, the same order receiving and matching use."""
    current = load_invoice(db, ctx, invoice_id)
    po_ids = sorted({p for p in (current.purchase_order_id, *extra_po_ids) if p}, key=str)
    for po_id in po_ids:
        lock_po(db, ctx.organization_id, po_id)
    inv = load_invoice(db, ctx, invoice_id, for_update=True)
    if inv.purchase_order_id and inv.purchase_order_id not in po_ids:
        lock_po(db, ctx.organization_id, inv.purchase_order_id)  # changed meanwhile
    return inv


def lines_of(db: Session, inv: Invoice) -> list[InvoiceLine]:
    return list(
        db.scalars(
            select(InvoiceLine)
            .where(
                InvoiceLine.organization_id == inv.organization_id, InvoiceLine.invoice_id == inv.id
            )
            .order_by(InvoiceLine.line_number)
        )
    )


def latest_match(db: Session, inv: Invoice) -> InvoiceMatch | None:
    return db.scalars(
        select(InvoiceMatch)
        .where(
            InvoiceMatch.organization_id == inv.organization_id, InvoiceMatch.invoice_id == inv.id
        )
        .order_by(InvoiceMatch.evaluated_at.desc(), InvoiceMatch.created_at.desc())
        .limit(1)
    ).one_or_none()


# --- Creation -------------------------------------------------------------------------------


def _write(
    db: Session,
    ctx: OrgContext | None,
    org_id: uuid.UUID,
    header: HeaderIn,
    lines: list[LineIn],
    source_document_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
) -> Invoice:
    if not lines:
        raise InvoiceRuleError("An invoice needs at least one line")
    check_currency(db, org_id, header.currency)
    validate_values(
        lines,
        total_amount=header.total_amount,
        other_amounts=(
            header.subtotal,
            header.tax_amount,
            header.shipping_amount,
            header.discount_amount,
        ),
        invoice_date=header.invoice_date,
        due_date=header.due_date,
    )
    po = None
    if header.purchase_order_id:
        # Lock before the invoice exists, so concurrent invoices on this PO are
        # received and matched strictly one after another (INV-01).
        po = lock_po(db, org_id, header.purchase_order_id)
        if po is None:
            raise NotFoundError("Purchase order not found")
    inv = Invoice(
        organization_id=org_id,
        invoice_number=header.invoice_number.strip(),
        invoice_number_normalized=engine.normalize_invoice_number(header.invoice_number),
        vendor_name_extracted=header.vendor_name_extracted,
        vendor_id=header.vendor_id,
        purchase_order_number_extracted=header.purchase_order_number_extracted,
        purchase_order_id=po.id if po else None,
        project_id=po.project_id if po else None,
        source_document_id=source_document_id,
        invoice_date=header.invoice_date,
        due_date=header.due_date,
        received_at=datetime.now(UTC),
        currency=header.currency,
        tax_amount=header.tax_amount,
        shipping_amount=header.shipping_amount,
        discount_amount=header.discount_amount,
        total_amount=header.total_amount,
        subtotal=ZERO,
        status=InvoiceStatus.MATCHING,
        created_by_user_id=user_id,
        version=1,
    )
    db.add(inv)
    db.flush()
    _replace_lines(db, inv, lines)
    inv.subtotal = (
        header.subtotal
        if header.subtotal is not None
        else quantize_amount(sum((ln.line_total for ln in lines_of(db, inv)), ZERO))
    )
    db.flush()
    record_audit(
        db,
        ctx=ctx,
        organization_id=org_id,
        action="invoice.created",
        entity_type="invoice",
        entity_id=inv.id,
        after={
            "invoice_number": inv.invoice_number,
            "total_amount": inv.total_amount,
            "source_document_id": source_document_id,
            "purchase_order_id": inv.purchase_order_id,
            "vendor_id": inv.vendor_id,
        },
    )
    return inv


def check_currency(db: Session, org_id: uuid.UUID, currency: str) -> None:
    """Multi-currency conversion is deferred (decision 10): refuse, do not guess."""
    org_currency = db.scalar(select(Organization.default_currency).where(Organization.id == org_id))
    if currency != org_currency:
        raise InvoiceRuleError(
            f"Invoices in {currency} are not supported: this organization works in "
            f"{org_currency} and currency conversion is not available. Ask the supplier for "
            f"an invoice in {org_currency}."
        )


def validate_values(
    lines: list[LineIn],
    *,
    total_amount: Decimal,
    other_amounts: tuple[Decimal | None, ...] = (),
    invoice_date: date | None = None,
    due_date: date | None = None,
) -> None:
    """Domain checks shared by create and edit (INV-11, INV-17)."""
    if total_amount <= 0:
        raise InvoiceRuleError(
            "The invoice total must be greater than zero. Credit notes and zero-value invoices "
            "are not supported yet; record them in the accounting system."
        )
    for amount in (total_amount, *other_amounts):
        if amount is not None and abs(amount) >= MAX_AMOUNT:
            raise InvoiceRuleError("An amount is too large to be a valid invoice amount")
        if amount is not None and amount < 0:
            raise InvoiceRuleError("Tax, shipping, discount and subtotal cannot be negative")
    for number, ln in enumerate(lines, start=1):
        if ln.quantity <= 0:
            raise InvoiceRuleError(
                f"Line {number}: quantity must be greater than zero (credit notes and returns "
                "are not supported yet)"
            )
        if ln.unit_price < 0:
            raise InvoiceRuleError(f"Line {number}: unit price cannot be negative")
        if ln.quantity >= MAX_UNIT_VALUE or ln.unit_price >= MAX_UNIT_VALUE:
            raise InvoiceRuleError(f"Line {number}: quantity or unit price is too large")
        total = ln.line_total if ln.line_total is not None else ln.quantity * ln.unit_price
        if abs(total) >= MAX_AMOUNT or ln.quantity * ln.unit_price >= MAX_AMOUNT:
            raise InvoiceRuleError(f"Line {number}: line total is too large")
    if invoice_date and due_date and due_date < invoice_date:
        raise InvoiceRuleError("The due date cannot be before the invoice date")


def _replace_lines(db: Session, inv: Invoice, lines: list[LineIn]) -> None:
    for old in lines_of(db, inv):
        db.delete(old)
    db.flush()
    for number, ln in enumerate(lines, start=1):
        db.add(
            InvoiceLine(
                organization_id=inv.organization_id,
                invoice_id=inv.id,
                line_number=number,
                purchase_order_line_id=ln.purchase_order_line_id,
                material_id=ln.material_id,
                description=ln.description[:500],
                quantity=ln.quantity,
                unit_of_measure=ln.unit_of_measure,
                unit_price=ln.unit_price,
                # Keep the total as printed (if given) so arithmetic errors stay visible.
                line_total=ln.line_total
                if ln.line_total is not None
                else compute_line_total(ln.quantity, ln.unit_price),
                cost_code_id=ln.cost_code_id,
            )
        )
    db.flush()


def _dec(value: Any, default: Decimal | None = None) -> Decimal | None:
    return Decimal(str(value)) if value not in (None, "") else default


def create_from_document(db: Session, ctx: OrgContext, document_id: uuid.UUID) -> Invoice:
    doc = documents.get_visible(db, ctx, document_id, for_update=True)
    if doc.document_type is not DocumentType.INVOICE:
        raise InvoiceRuleError("Only invoice documents can become invoices")
    if doc.processing_status not in (ProcessingStatus.COMPLETED, ProcessingStatus.EXTRACTED):
        raise InvoiceRuleError("Review the document's extraction before creating an invoice")
    existing = db.scalar(
        select(Invoice.id).where(
            Invoice.organization_id == ctx.organization_id, Invoice.source_document_id == doc.id
        )
    )
    if existing:
        raise ConflictError(
            "An invoice already exists for this document", details={"invoice_id": str(existing)}
        )
    ext = documents.latest_extraction(db, doc.id)
    if (
        ext is None
        or ext.extracted_json is None
        or ext.review_status in (ReviewStatus.REJECTED, ReviewStatus.SUPERSEDED)
    ):
        raise InvoiceRuleError("The document has no usable extraction")
    data = ext.extracted_json
    if not data.get("invoice_number"):
        raise InvoiceRuleError("The extraction has no invoice number; correct it in review first")
    org = db.get_one(Organization, ctx.organization_id)
    vendor = resolve_vendor(db, ctx.organization_id, data.get("vendor_name"))
    po = resolve_po(db, ctx.organization_id, data.get("purchase_order_number"))
    materials = {
        m.sku_or_code.upper(): m.id
        for m in db.scalars(select(Material).where(Material.organization_id == ctx.organization_id))
    }
    raw_lines = data.get("line_items") or []
    if not raw_lines:
        raise InvoiceRuleError("The extraction has no line items; correct it in review first")
    incomplete = [
        str(n)
        for n, li in enumerate(raw_lines, start=1)
        if li.get("quantity") in (None, "") or li.get("unit_price") in (None, "")
    ]
    if incomplete:
        # Never default a missing price or quantity to zero (INV-16).
        raise InvoiceRuleError(
            f"Line(s) {', '.join(incomplete)} have no quantity or unit price; correct the "
            "extraction in review first"
        )
    lines = [
        LineIn(
            description=li.get("description") or "(no description)",
            quantity=_dec(li.get("quantity"), ZERO) or ZERO,
            unit_price=_dec(li.get("unit_price"), ZERO) or ZERO,
            unit_of_measure=li.get("unit_of_measure"),
            line_total=_dec(li.get("line_total")),
            material_id=materials.get((li.get("material_code") or "").upper()),
        )
        for li in raw_lines
    ]
    header = HeaderIn(
        invoice_number=str(data["invoice_number"]),
        vendor_id=vendor.id if vendor else None,
        vendor_name_extracted=data.get("vendor_name"),
        purchase_order_id=po.id if po else None,
        purchase_order_number_extracted=data.get("purchase_order_number"),
        invoice_date=_date(data.get("invoice_date")),
        due_date=_date(data.get("due_date")),
        currency=data.get("currency") or org.default_currency,
        subtotal=_dec(data.get("subtotal")),
        tax_amount=_dec(data.get("tax_amount"), ZERO) or ZERO,
        shipping_amount=_dec(data.get("shipping_amount"), ZERO) or ZERO,
        discount_amount=_dec(data.get("discount_amount"), ZERO) or ZERO,
        total_amount=_dec(data.get("total_amount"), ZERO) or ZERO,
    )
    inv = _write(db, ctx, ctx.organization_id, header, lines, doc.id, ctx.user_id)
    doc.related_entity_type, doc.related_entity_id = "invoice", inv.id
    match(db, ctx, inv)
    return inv


def _date(value: Any) -> date | None:
    return date.fromisoformat(str(value)) if value else None


def create_manual(
    db: Session,
    ctx: OrgContext,
    header: HeaderIn,
    lines: list[LineIn],
    source_document_id: uuid.UUID | None = None,
) -> Invoice:
    """Keyed-in invoice. It may be linked to an uploaded invoice document whose
    extraction could not produce an invoice (INV-04); one invoice per document."""
    doc = None
    if source_document_id is not None:
        doc = documents.get_visible(db, ctx, source_document_id, for_update=True)
        if doc.document_type is not DocumentType.INVOICE:
            raise InvoiceRuleError("Only invoice documents can be linked to an invoice")
        existing = db.scalar(
            select(Invoice.id).where(
                Invoice.organization_id == ctx.organization_id,
                Invoice.source_document_id == doc.id,
            )
        )
        if existing:
            raise ConflictError(
                "An invoice already exists for this document",
                details={"invoice_id": str(existing)},
            )
    inv = _write(db, ctx, ctx.organization_id, header, lines, doc.id if doc else None, ctx.user_id)
    if doc is not None:
        doc.related_entity_type, doc.related_entity_id = "invoice", inv.id
    match(db, ctx, inv)
    return inv


# --- Matching -------------------------------------------------------------------------------


def _policy(org: Organization) -> engine.Policy:
    cfg = (org.settings_json or {}).get("matching", {})
    defaults = engine.Policy()
    return engine.Policy(
        price_tolerance_pct=Decimal(
            str(cfg.get("price_tolerance_pct", defaults.price_tolerance_pct))
        ),
        price_tolerance_amount=Decimal(
            str(cfg.get("price_tolerance_amount", defaults.price_tolerance_amount))
        ),
        quantity_tolerance_pct=Decimal(
            str(cfg.get("quantity_tolerance_pct", defaults.quantity_tolerance_pct))
        ),
        rounding_tolerance=Decimal(str(cfg.get("rounding_tolerance", defaults.rounding_tolerance))),
    )


def _previously_billed(
    db: Session, inv: Invoice, po: PurchaseOrder
) -> tuple[dict[uuid.UUID, Decimal], dict[uuid.UUID, list[str]]]:
    """Quantity billed per PO line on other invoices that come "before" this one:
    every approved/exported invoice (a committed claim, whenever it arrived) and every
    open invoice received earlier. Changes to an earlier invoice re-match the later
    ones (INV-02), so whichever invoice pushes the total over the limit is flagged."""
    rows = db.execute(
        select(InvoiceLine.purchase_order_line_id, InvoiceLine.quantity, Invoice.id)
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .where(
            Invoice.organization_id == inv.organization_id,
            Invoice.purchase_order_id == po.id,
            Invoice.id != inv.id,
            Invoice.status.in_(BILLABLE_STATUSES),
            or_(
                Invoice.status.in_(COMMITTED_STATUSES),
                Invoice.received_at < inv.received_at,
                and_(Invoice.received_at == inv.received_at, Invoice.created_at < inv.created_at),
            ),
            InvoiceLine.purchase_order_line_id.is_not(None),
        )
    ).all()
    qty: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    ids: dict[uuid.UUID, list[str]] = defaultdict(list)
    for line_id, quantity, invoice_id in rows:
        if line_id is None:
            continue
        qty[line_id] += quantity
        ids[line_id].append(str(invoice_id))
    return qty, ids


def accepted_for_billing(db: Session, po: PurchaseOrder) -> dict[uuid.UUID, Decimal]:
    """Accepted quantity per PO line that supports billing: confirmed deliveries only.

    A disputed delivery still counts as physically received for the PO's receiving
    status (A-09), but it does not support an invoice until the dispute is settled
    (INV-06, D-84)."""
    rows = db.execute(
        select(DeliveryLine.purchase_order_line_id, DeliveryLine.quantity_accepted)
        .join(DeliveryRecord, DeliveryRecord.id == DeliveryLine.delivery_record_id)
        .where(
            DeliveryRecord.organization_id == po.organization_id,
            DeliveryRecord.purchase_order_id == po.id,
            DeliveryRecord.status == DeliveryStatus.CONFIRMED,
        )
    ).all()
    accepted: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for line_id, qty in rows:
        accepted[line_id] += qty
    return accepted


def _po_facts(db: Session, inv: Invoice, po: PurchaseOrder) -> engine.POFacts:
    lines = po_service.lines_of(db, po)
    receipts = accepted_for_billing(db, po)
    billed, billed_ids = _previously_billed(db, inv, po)
    return engine.POFacts(
        id=po.id,
        po_number=po.po_number,
        status=po.status.value,
        vendor_id=po.vendor_id,
        currency=po.currency,
        revision=po.revision,
        has_been_sent=po.sent_revision is not None,
        lines=tuple(
            engine.POLineFacts(
                id=pl.id,
                line_number=pl.line_number,
                description=pl.description,
                material_id=pl.material_id,
                unit_of_measure=pl.unit_of_measure,
                unit_price=pl.unit_price,
                quantity_ordered=pl.quantity_ordered,
                quantity_cancelled=pl.quantity_cancelled,
                accepted=receipts[pl.id],
                previously_billed=billed[pl.id],
                billed_by_invoice_ids=tuple(billed_ids[pl.id]),
            )
            for pl in lines
        ),
    )


def _duplicates(db: Session, inv: Invoice) -> list[engine.DuplicateCandidate]:
    """Same vendor (or, when the vendor is unknown, the same extracted vendor name) and
    the same invoice number after normalization (INV-18). Numbers are compared with
    the current normalization rule, so rows stored under an older rule still match."""
    stmt = select(Invoice).where(
        Invoice.organization_id == inv.organization_id,
        Invoice.id != inv.id,
        Invoice.status.notin_([InvoiceStatus.REJECTED, InvoiceStatus.VOID]),
    )
    if inv.vendor_id is not None:
        stmt = stmt.where(Invoice.vendor_id == inv.vendor_id)
        same_vendor = None
    else:
        same_vendor = _norm_vendor(inv.vendor_name_extracted)
        if not same_vendor:
            return []
        stmt = stmt.where(Invoice.vendor_name_extracted.is_not(None))
    number = engine.normalize_invoice_number(inv.invoice_number)
    return [
        engine.DuplicateCandidate(o.id, o.invoice_number, o.total_amount, o.status.value)
        for o in db.scalars(stmt.order_by(Invoice.received_at, Invoice.created_at))
        if engine.normalize_invoice_number(o.invoice_number) == number
        and (same_vendor is None or _norm_vendor(o.vendor_name_extracted) == same_vendor)
    ]


def _vendor_status(db: Session, inv: Invoice) -> str | None:
    if inv.vendor_id is None:
        return None
    status = db.scalar(
        select(Vendor.status).where(
            Vendor.organization_id == inv.organization_id, Vendor.id == inv.vendor_id
        )
    )
    return status.value if status is not None else None


@dataclass
class _Evaluation:
    result: engine.MatchResult
    policy: engine.Policy
    po: PurchaseOrder | None
    lines: list[InvoiceLine]


def _evaluate(db: Session, inv: Invoice, *, lock: bool) -> _Evaluation:
    """Gather the facts and run the pure engine (no writes)."""
    org = db.get_one(Organization, inv.organization_id)
    policy = _policy(org)
    po = None
    if inv.purchase_order_id:
        po = (
            lock_po(db, inv.organization_id, inv.purchase_order_id)
            if lock
            else db.get(PurchaseOrder, inv.purchase_order_id)
        )
        if po is None:
            raise NotFoundError("Purchase order not found")
    lines = lines_of(db, inv)
    facts = engine.InvoiceFacts(
        vendor_id=inv.vendor_id,
        vendor_name_extracted=inv.vendor_name_extracted,
        purchase_order_number_extracted=inv.purchase_order_number_extracted,
        currency=inv.currency,
        subtotal=inv.subtotal,
        tax_amount=inv.tax_amount,
        shipping_amount=inv.shipping_amount,
        discount_amount=inv.discount_amount,
        total_amount=inv.total_amount,
        non_po_confirmed=inv.non_po_confirmed,
        lines=tuple(
            engine.InvoiceLineFacts(
                id=ln.id,
                line_number=ln.line_number,
                description=ln.description,
                quantity=ln.quantity,
                unit_of_measure=ln.unit_of_measure,
                unit_price=ln.unit_price,
                line_total=ln.line_total,
                purchase_order_line_id=ln.purchase_order_line_id,
                material_id=ln.material_id,
            )
            for ln in lines
        ),
        vendor_status=_vendor_status(db, inv),
    )
    result = engine.evaluate(
        facts, _po_facts(db, inv, po) if po else None, policy, _duplicates(db, inv)
    )
    # Optional statistical flags (AI_OPPORTUNITIES_PLAN.md §2.8): never blocking.
    from app.modules.ai_assist import anomalies, features  # local: avoid an import cycle

    if features.enabled(org, "anomaly_flags"):
        result.findings.extend(anomalies.findings(db, inv, lines, anomaly_thresholds(org)))
    return _Evaluation(result, policy, po, lines)


def anomaly_thresholds(org: Organization) -> tuple[Decimal, ...]:
    from app.modules.ai_assist.anomalies import DEFAULT_THRESHOLDS

    raw = ((org.settings_json or {}).get("ai") or {}).get("approval_thresholds")
    try:
        return tuple(Decimal(str(v)) for v in raw) if raw else DEFAULT_THRESHOLDS
    except (ArithmeticError, TypeError, ValueError):
        return DEFAULT_THRESHOLDS


def unresolved_findings(db: Session, inv: Invoice) -> list[engine.Finding]:
    """Blocking findings if matching ran *now*, minus those already accepted by an
    authorized person. Used to re-validate at approval time (INV-03); writes nothing."""
    result = _evaluate(db, inv, lock=False).result
    accepted = exceptions.accepted_fingerprints(db, inv.organization_id, "invoice", inv.id)
    return [f for f in result.blocking_findings if f.fingerprint not in accepted]


def match(db: Session, ctx: OrgContext | None, inv: Invoice) -> InvoiceMatch:
    if inv.status not in EDITABLE_STATUSES:
        raise ConflictError(f"A {inv.status.value} invoice cannot be re-matched")
    evaluation = _evaluate(db, inv, lock=True)  # PO row lock held until commit (INV-01)
    result, policy, po, lines = (
        evaluation.result,
        evaluation.policy,
        evaluation.po,
        evaluation.lines,
    )
    if po is not None:
        inv.project_id = po.project_id
    # Persist the mapping the engine applied, so the user sees (and can change) it.
    by_id = {ln.id: ln for ln in lines}
    for lr in result.line_results:
        if lr.purchase_order_line_id and by_id[lr.invoice_line_id].purchase_order_line_id is None:
            by_id[lr.invoice_line_id].purchase_order_line_id = lr.purchase_order_line_id

    actor = ctx.user_id if ctx else None
    open_excs, accepted = exceptions.sync_findings(
        db,
        organization_id=inv.organization_id,
        entity_type="invoice",
        entity_id=inv.id,
        findings=result.findings,
        actor_id=actor,
        project_id=inv.project_id,
        vendor_id=inv.vendor_id,
    )
    blocking_open = [e for e in open_excs if e.blocking]
    status = (
        MatchStatus.EXCEPTION
        if blocking_open
        else MatchStatus.MANUALLY_APPROVED
        if any(f.blocking for f in accepted)  # a reviewed advisory flag is not an override
        else MatchStatus.MATCHED
    )
    record = InvoiceMatch(
        organization_id=inv.organization_id,
        invoice_id=inv.id,
        purchase_order_id=po.id if po else None,
        match_type=MatchType.THREE_WAY if result.match_type == "three_way" else MatchType.NON_PO,
        status=status,
        quantity_variance_json=to_json_safe([asdict(r) for r in result.line_results]),
        price_variance_json=to_json_safe(
            [{"fingerprint": f.fingerprint, **asdict(f)} for f in result.findings]
        ),
        total_variance=result.total_variance,
        tolerance_policy_version=policy.version,
        evidence_json=result.evidence,
        evaluated_at=datetime.now(UTC),
        evaluated_by_user_id=actor,
    )
    db.add(record)
    previous = inv.status
    inv.status = InvoiceStatus.EXCEPTION if blocking_open else InvoiceStatus.PENDING_APPROVAL
    if blocking_open:
        approvals.cancel_active(
            db,
            ctx,
            inv.organization_id,
            ApprovalEntity.INVOICE,
            inv.id,
            "Matching found open exceptions",
        )
    elif approvals.active_request(db, inv.organization_id, ApprovalEntity.INVOICE, inv.id) is None:
        db.flush()
        approvals.open_request(
            db,
            organization_id=inv.organization_id,
            actor=ctx,
            entity_type=ApprovalEntity.INVOICE,
            entity_id=inv.id,
            entity_revision=inv.version,
            amount=inv.total_amount,
            currency=inv.currency,
            project_id=inv.project_id,
            requested_by=inv.created_by_user_id,
            excluded_user_ids=invoice_editors(db, inv),
            non_po=inv.purchase_order_id is None,
            vendor_approved=_vendor_approved(db, inv.organization_id, inv.vendor_id),
        )
    inv.version += 1
    db.flush()
    record_audit(
        db,
        ctx=ctx,
        organization_id=inv.organization_id,
        action="invoice.matched",
        entity_type="invoice",
        entity_id=inv.id,
        before={"status": previous},
        after={
            "status": inv.status,
            "match_status": status,
            "match_type": record.match_type,
            "policy": policy.version,
            "open_exceptions": [e.exception_type for e in blocking_open],
            "accepted_findings": [f.type for f in accepted],
        },
    )
    return record


# --- Corrections and decisions ----------------------------------------------------------------


def _line_snapshot(db: Session, inv: Invoice) -> list[dict[str, Any]]:
    return [
        {
            "line_number": ln.line_number,
            "description": ln.description,
            "quantity": ln.quantity,
            "unit_of_measure": ln.unit_of_measure,
            "unit_price": ln.unit_price,
            "line_total": ln.line_total,
            "purchase_order_line_id": ln.purchase_order_line_id,
            "material_id": ln.material_id,
        }
        for ln in lines_of(db, inv)
    ]


def update(
    db: Session,
    ctx: OrgContext,
    inv: Invoice,
    version: int,
    changes: dict[str, Any],
    lines: list[LineIn] | None,
) -> None:
    """Authorized correction of header fields and/or lines (INV-08).

    ``purchase_order_id``/``vendor_id``/``project_id`` may be set to ``None`` to clear
    them. The caller must hold the PO lock(s) (``lock_invoice``)."""
    check_version(inv.version, version)
    if inv.status not in EDITABLE_STATUSES:
        raise ConflictError(
            f"A {inv.status.value} invoice cannot be edited; use a controlled revision instead"
        )
    before: dict[str, Any] = {k: getattr(inv, k) for k in changes}
    old_po_id = inv.purchase_order_id
    po_changed = "purchase_order_id" in changes and changes["purchase_order_id"] != old_po_id
    if changes.get("purchase_order_id"):
        po = lock_po(db, ctx.organization_id, changes["purchase_order_id"])
        if po is None:
            raise NotFoundError("Purchase order not found")
    if changes.get("project_id") and (
        db.scalar(
            select(Project.id).where(
                Project.organization_id == ctx.organization_id,
                Project.id == changes["project_id"],
            )
        )
        is None
    ):
        raise NotFoundError("Project not found")
    if changes.get("vendor_id"):
        vendor = db.scalars(
            select(Vendor).where(
                Vendor.organization_id == ctx.organization_id, Vendor.id == changes["vendor_id"]
            )
        ).one_or_none()
        if vendor is None:
            raise NotFoundError("Vendor not found")
    if "currency" in changes:
        check_currency(db, ctx.organization_id, changes["currency"])
    current_lines = (
        lines
        if lines is not None
        else [
            LineIn(
                description=ln.description,
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                line_total=ln.line_total,
            )
            for ln in lines_of(db, inv)
        ]
    )
    validate_values(
        current_lines,
        total_amount=changes.get("total_amount", inv.total_amount),
        other_amounts=tuple(
            changes.get(k, getattr(inv, k))
            for k in ("subtotal", "tax_amount", "shipping_amount", "discount_amount")
        ),
        invoice_date=changes.get("invoice_date", inv.invoice_date),
        due_date=changes.get("due_date", inv.due_date),
    )
    lines_before = _line_snapshot(db, inv) if lines is not None or po_changed else None
    for key, value in changes.items():
        setattr(inv, key, value)
    if "invoice_number" in changes:
        inv.invoice_number_normalized = engine.normalize_invoice_number(inv.invoice_number)
    if "purchase_order_id" in changes and not changes["purchase_order_id"]:
        inv.project_id = None
    if lines is not None:
        _replace_lines(db, inv, lines)
        if "subtotal" not in changes:
            inv.subtotal = quantize_amount(sum((ln.line_total for ln in lines_of(db, inv)), ZERO))
    elif po_changed:
        # Line links to the old PO's lines are meaningless on another PO (or none).
        for ln in lines_of(db, inv):
            ln.purchase_order_line_id = None
    if po_changed:
        inv.non_po_confirmed = False  # a non-PO confirmation does not carry over
    db.flush()
    after: dict[str, Any] = {**changes, "lines_replaced": lines is not None}
    if lines_before is not None:
        before["lines"] = lines_before
        after["lines"] = _line_snapshot(db, inv)
    record_audit(
        db,
        ctx=ctx,
        action="invoice.corrected",
        entity_type="invoice",
        entity_id=inv.id,
        before=before,
        after=after,
    )
    # Approvals given on the old data must not carry over to corrected data.
    approvals.cancel_active(
        db, ctx, inv.organization_id, ApprovalEntity.INVOICE, inv.id, "Invoice data corrected"
    )
    match(db, ctx, inv)  # every authorized correction triggers re-validation
    # Billed quantities on the PO(s) may have changed: re-check the other open
    # invoices there, so cumulative over-billing cannot hide behind order (INV-02).
    for po_id in {old_po_id, inv.purchase_order_id}:
        if po_id:
            rematch_open_invoices(db, ctx, inv.organization_id, po_id, exclude=inv.id)


def rematch_open_invoices(
    db: Session,
    ctx: OrgContext | None,
    org_id: uuid.UUID,
    po_id: uuid.UUID,
    *,
    exclude: uuid.UUID | None = None,
) -> list[Invoice]:
    """Re-run matching for every editable invoice on a PO (caller holds the PO lock).

    ``match`` cancels the active approval of any invoice that now has a blocking
    finding. Invoices are processed in receipt order, so each sees the earlier ones."""
    lock_po(db, org_id, po_id)
    stmt = (
        select(Invoice)
        .where(
            Invoice.organization_id == org_id,
            Invoice.purchase_order_id == po_id,
            Invoice.status.in_(EDITABLE_STATUSES),
        )
        .order_by(Invoice.received_at, Invoice.created_at)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if exclude is not None:
        stmt = stmt.where(Invoice.id != exclude)
    affected = list(db.scalars(stmt))
    for other in affected:
        match(db, ctx, other)
    db.flush()
    return affected


def after_receipt_changed(
    db: Session, ctx: OrgContext, purchase_order_id: uuid.UUID, reason: str
) -> None:
    """Hook for receiving: a delivery was reversed or disputed (INV-03, decision 9).

    Re-matches the PO's open invoices against the new accepted quantities; any whose
    approval is now unsupported gets it cancelled by ``match``."""
    affected = rematch_open_invoices(db, ctx, ctx.organization_id, purchase_order_id)
    if affected:
        record_audit(
            db,
            ctx=ctx,
            action="invoice.rematched_after_receipt_change",
            entity_type="purchase_order",
            entity_id=purchase_order_id,
            after={"invoice_ids": [i.id for i in affected]},
            reason=reason,
        )


def reject(
    db: Session,
    ctx: OrgContext,
    inv: Invoice,
    version: int,
    reason: str,
    duplicate_of: uuid.UUID | None = None,
) -> None:
    check_version(inv.version, version)
    if inv.status not in EDITABLE_STATUSES:
        raise ConflictError(f"A {inv.status.value} invoice cannot be rejected")
    previous = inv.status
    approvals.cancel_active(
        db, ctx, inv.organization_id, ApprovalEntity.INVOICE, inv.id, "Invoice rejected"
    )
    inv.status = InvoiceStatus.REJECTED
    inv.status_reason = reason
    inv.duplicate_of_invoice_id = duplicate_of
    inv.version += 1
    now = datetime.now(UTC)
    for exc in exceptions.for_entity(db, inv.organization_id, "invoice", inv.id):
        if exc.status in OPEN_STATUSES:
            exc.status = ExceptionStatus.DISMISSED
            exc.resolution_code, exc.resolution_notes = "invoice_rejected", reason
            exc.resolved_at, exc.resolved_by_user_id = now, ctx.user_id
    record_audit(
        db,
        ctx=ctx,
        action="invoice.rejected",
        entity_type="invoice",
        entity_id=inv.id,
        before={"status": previous},
        after={"status": inv.status, "duplicate_of": duplicate_of},
        reason=reason,
    )
    db.flush()
    if inv.purchase_order_id:
        # Its quantities no longer count as billed: later invoices may now be clean.
        rematch_open_invoices(db, ctx, inv.organization_id, inv.purchase_order_id)


def after_exception_resolved(
    db: Session, ctx: OrgContext, resolution: dict[str, Any], evidence: dict[str, Any], notes: str
) -> None:
    """Apply the consequence of a resolution to the invoice, then re-evaluate."""
    if resolution["entity_type"] != "invoice":
        return
    inv = lock_invoice(db, ctx, resolution["entity_id"])
    if inv.status not in EDITABLE_STATUSES:
        return
    code = resolution["code"]
    if code == "duplicate_confirmed":
        other = evidence.get("other_invoice_id")
        reject(
            db,
            ctx,
            inv,
            inv.version,
            f"Confirmed duplicate: {notes}",
            uuid.UUID(other) if other else None,
        )
        return
    if code == "non_po_confirmed":
        inv.non_po_confirmed = True
        record_audit(
            db,
            ctx=ctx,
            action="invoice.non_po_confirmed",
            entity_type="invoice",
            entity_id=inv.id,
            reason=notes,
        )
    match(db, ctx, inv)


# --- Approval integration (Phase 6) ------------------------------------------------------------


def invoice_editors(db: Session, inv: Invoice) -> set[uuid.UUID]:
    """People who created or changed this invoice's data, or confirmed it as non-PO,
    may not approve it (§5.7, decision 3)."""
    ids: set[uuid.UUID] = {u for u in [inv.created_by_user_id] if u}
    ids |= {
        a
        for a in db.scalars(
            select(AuditLog.actor_id).where(
                AuditLog.organization_id == inv.organization_id,
                AuditLog.entity_id == inv.id,
                # Whoever waived the PO requirement may not also approve (APR-05).
                AuditLog.action.in_(
                    ["invoice.created", "invoice.corrected", "invoice.non_po_confirmed"]
                ),
            )
        )
        if a
    }
    if inv.source_document_id:
        ids |= {
            a
            for a in db.scalars(
                select(AuditLog.actor_id).where(
                    AuditLog.organization_id == inv.organization_id,
                    AuditLog.entity_id == inv.source_document_id,
                    AuditLog.action == "document.extraction_reviewed",
                )
            )
            if a
        }
    return ids


def _vendor_approved(db: Session, org_id: uuid.UUID, vendor_id: uuid.UUID | None) -> bool:
    """Feeds the ``vendor_approved`` policy condition (unknown vendor counts as not approved)."""
    if vendor_id is None:
        return False
    return bool(
        db.scalar(
            select(Vendor.approved_vendor).where(
                Vendor.organization_id == org_id, Vendor.id == vendor_id
            )
        )
    )


def _invoice_for(db: Session, request: ApprovalRequest) -> Invoice:
    return db.scalars(
        select(Invoice)
        .where(Invoice.organization_id == request.organization_id, Invoice.id == request.entity_id)
        .with_for_update()
    ).one()


def _on_approved(
    db: Session, ctx: OrgContext, request: ApprovalRequest, comment: str | None
) -> None:
    inv = _invoice_for(db, request)
    # Facts may have changed since the request opened (e.g. a delivery was reversed):
    # the final approval re-validates against current data (INV-03, decision 9).
    if inv.status in EDITABLE_STATUSES:
        problems = unresolved_findings(db, inv)
        if problems:
            raise ConflictError(
                "This invoice no longer passes matching ("
                + "; ".join(sorted({f.title for f in problems}))
                + "). Re-run matching before approving.",
                details={"findings": sorted({f.type for f in problems})},
            )
    previous = inv.status
    inv.status = InvoiceStatus.APPROVED
    inv.version += 1
    record_audit(
        db,
        ctx=ctx,
        action="invoice.approved",
        entity_type="invoice",
        entity_id=inv.id,
        before={"status": previous},
        after={
            "status": inv.status,
            "approval_request_id": request.id,
            "total_amount": inv.total_amount,
        },
        reason=comment,
    )


def _on_rejected(
    db: Session, ctx: OrgContext, request: ApprovalRequest, reason: str | None
) -> None:
    inv = _invoice_for(db, request)
    previous = inv.status
    inv.status, inv.status_reason = InvoiceStatus.REJECTED, f"Rejected in approval: {reason}"
    inv.version += 1
    record_audit(
        db,
        ctx=ctx,
        action="invoice.rejected",
        entity_type="invoice",
        entity_id=inv.id,
        before={"status": previous},
        after={"status": inv.status, "approval_request_id": request.id},
        reason=reason,
    )


approvals.register_handlers(ApprovalEntity.INVOICE, _on_approved, _on_rejected)
