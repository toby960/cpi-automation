"""Receiving use cases: deliveries are immutable events; corrections are reversals."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.permissions import Permission
from app.core.sequences import next_number
from app.core.tenancy import OrgContext
from app.modules.audit.service import record_audit
from app.modules.documents import service as documents
from app.modules.documents.models import DocumentType
from app.modules.organizations.models import Organization
from app.modules.projects.access import ensure_project_access
from app.modules.purchase_orders import rules as po_rules
from app.modules.purchase_orders import service as po_service
from app.modules.receiving.models import DeliveryLine, DeliveryRecord, DeliveryStatus
from app.modules.receiving.rules import (
    LineOutcome,
    ReceivingRuleError,
    check_over_receipt,
    validate_outcome,
)

RECEIPT_BACKDATE_DAYS = 7

# Evidence a delivery can cite: tickets, receipts and photos ("other").
EVIDENCE_TYPES = frozenset({DocumentType.DELIVERY_TICKET, DocumentType.RECEIPT, DocumentType.OTHER})


def same_unit(a: str, b: str) -> bool:
    """Units compare case- and space-insensitively ("EA" == "ea"); no conversion (A-04)."""
    return a.strip().lower() == b.strip().lower()


class OverReceiptError(AppError):
    status_code = 422
    code = "over_receipt"


@dataclass(frozen=True)
class LineInput:
    purchase_order_line_id: uuid.UUID
    quantity_delivered: Decimal
    quantity_accepted: Decimal
    quantity_damaged: Decimal
    quantity_rejected: Decimal
    unit_of_measure: str | None
    condition_notes: str | None


def tolerance_pct(org: Organization) -> Decimal:
    cfg = (org.settings_json or {}).get("receiving", {})
    return Decimal(str(cfg.get("over_receipt_tolerance_pct", "0")))


def load_delivery(
    db: Session, ctx: OrgContext, delivery_id: uuid.UUID, *, for_update: bool = False
) -> DeliveryRecord:
    stmt = select(DeliveryRecord).where(
        DeliveryRecord.organization_id == ctx.organization_id, DeliveryRecord.id == delivery_id
    )
    if for_update:
        stmt = stmt.with_for_update()
    delivery = db.scalars(stmt).one_or_none()
    if delivery is None:
        raise NotFoundError("Delivery not found")
    ensure_project_access(ctx, delivery.project_id)
    return delivery


def lines_of(db: Session, delivery: DeliveryRecord) -> list[DeliveryLine]:
    return list(
        db.scalars(
            select(DeliveryLine)
            .where(
                DeliveryLine.organization_id == delivery.organization_id,
                DeliveryLine.delivery_record_id == delivery.id,
            )
            .order_by(DeliveryLine.created_at)
        )
    )


def record_delivery(
    db: Session,
    ctx: OrgContext,
    *,
    purchase_order_id: uuid.UUID,
    received_at: datetime | None,
    delivery_location: str | None,
    carrier_reference: str | None,
    source_document_id: uuid.UUID | None,
    notes: str | None,
    lines: list[LineInput],
    over_receipt_reason: str | None,
) -> DeliveryRecord:
    po = po_service.load_po(db, ctx, purchase_order_id, for_update=True)
    if not po_rules.can_receive(po.status, po.sent_revision):
        raise ConflictError(
            f"Goods cannot be received against a {po.status.value} purchase order"
            + ("" if po.sent_revision else " that has not been sent")
        )
    when = received_at or datetime.now(UTC)
    if when > datetime.now(UTC) + timedelta(hours=1):
        raise ReceivingRuleError("Received time cannot be in the future")
    # Goods cannot arrive long before the order existed (PROC-19). A short grace period
    # covers urgent deliveries whose PO paperwork followed (and timezones).
    if when.date() < po.order_date - timedelta(days=RECEIPT_BACKDATE_DAYS):
        raise ReceivingRuleError(
            f"Received date {when.date()} is more than {RECEIPT_BACKDATE_DAYS} days before the "
            f"purchase order date {po.order_date}"
        )

    po_lines = {ln.id: ln for ln in po_service.lines_of(db, po)}
    receipts = po_service.receipts_for(db, po, list(po_lines.values()))
    org = db.get_one(Organization, ctx.organization_id)
    tolerance = tolerance_pct(org)

    seen: set[uuid.UUID] = set()
    excesses: list[dict[str, str]] = []
    for li in lines:
        po_line = po_lines.get(li.purchase_order_line_id)
        if po_line is None:
            raise NotFoundError("Purchase order line not found on this purchase order")
        if po_line.id in seen:
            raise ReceivingRuleError(f"Line {po_line.line_number} appears twice in this delivery")
        seen.add(po_line.id)
        validate_outcome(
            LineOutcome(
                li.quantity_delivered,
                li.quantity_accepted,
                li.quantity_damaged,
                li.quantity_rejected,
            )
        )
        if li.unit_of_measure and not same_unit(li.unit_of_measure, po_line.unit_of_measure):
            # Unit conversion is out of MVP scope (A-04): mismatches need a person.
            raise ReceivingRuleError(
                f"Line {po_line.line_number}: unit '{li.unit_of_measure}' differs from the "
                f"ordered unit '{po_line.unit_of_measure}'"
            )
        excess = check_over_receipt(receipts[po_line.id], li.quantity_accepted, tolerance)
        if excess > 0:
            excesses.append({"line_number": str(po_line.line_number), "excess": str(excess)})

    if excesses:
        if not over_receipt_reason:
            raise OverReceiptError(
                "Accepting these quantities would exceed the ordered quantity. An authorized "
                "user can record it with an over-receipt reason.",
                details=excesses,
            )
        if not ctx.can(Permission.RECEIVING_OVERRIDE):
            raise PermissionDeniedError("You are not authorized to accept more than was ordered")

    if source_document_id is not None:
        doc = documents.get_visible(db, ctx, source_document_id, for_update=True)
        if doc.document_type not in EVIDENCE_TYPES:
            raise ReceivingRuleError(
                f"A {doc.document_type.value.replace('_', ' ')} document cannot be attached as "
                "delivery evidence; upload the delivery ticket or a photo"
            )
        if doc.related_entity_type == "delivery_record" and doc.related_entity_id is not None:
            raise ConflictError("This document is already attached to another delivery")
        doc.related_entity_type = "delivery_record"

    delivery = DeliveryRecord(
        organization_id=ctx.organization_id,
        delivery_number=next_number(db, ctx.organization_id, "DLV"),
        purchase_order_id=po.id,
        vendor_id=po.vendor_id,
        project_id=po.project_id,
        received_by_user_id=ctx.user_id,
        received_at=when,
        status=DeliveryStatus.CONFIRMED,
        delivery_location=delivery_location,
        carrier_reference=carrier_reference,
        source_document_id=source_document_id,
        notes=notes,
    )
    db.add(delivery)
    db.flush()
    if source_document_id is not None:
        doc.related_entity_id = delivery.id
    excess_lines = {e["line_number"] for e in excesses}
    for li in lines:
        po_line = po_lines[li.purchase_order_line_id]
        db.add(
            DeliveryLine(
                organization_id=ctx.organization_id,
                delivery_record_id=delivery.id,
                purchase_order_line_id=po_line.id,
                quantity_delivered=li.quantity_delivered,
                quantity_accepted=li.quantity_accepted,
                quantity_damaged=li.quantity_damaged,
                quantity_rejected=li.quantity_rejected,
                unit_of_measure=po_line.unit_of_measure,
                condition_notes=li.condition_notes,
                over_receipt_reason=over_receipt_reason
                if str(po_line.line_number) in excess_lines
                else None,
            )
        )
    db.flush()
    po_service.sync_receiving_status(db, po)
    record_audit(
        db,
        ctx=ctx,
        action="delivery.recorded",
        entity_type="delivery_record",
        entity_id=delivery.id,
        after={
            "delivery_number": delivery.delivery_number,
            "purchase_order_id": po.id,
            "lines": [
                {
                    "po_line": po_lines[li.purchase_order_line_id].line_number,
                    "delivered": li.quantity_delivered,
                    "accepted": li.quantity_accepted,
                    "damaged": li.quantity_damaged,
                    "rejected": li.quantity_rejected,
                }
                for li in lines
            ],
            "po_status": po.status,
        },
    )
    if excesses:
        record_audit(
            db,
            ctx=ctx,
            action="delivery.over_receipt_override",
            entity_type="delivery_record",
            entity_id=delivery.id,
            after={"lines": excesses},
            reason=over_receipt_reason,
        )
    return delivery


def reverse(db: Session, ctx: OrgContext, delivery: DeliveryRecord, reason: str) -> None:
    if delivery.status not in (DeliveryStatus.CONFIRMED, DeliveryStatus.DISPUTED):
        raise ConflictError(
            "This delivery is already reversed"
            if delivery.status is DeliveryStatus.REVERSED
            else f"A {delivery.status.value} delivery cannot be reversed"
        )
    po = po_service.load_po(db, ctx, delivery.purchase_order_id, for_update=True)
    previous = delivery.status
    delivery.status = DeliveryStatus.REVERSED
    delivery.status_reason = reason
    delivery.reversed_at, delivery.reversed_by_user_id = datetime.now(UTC), ctx.user_id
    db.flush()
    po_service.sync_receiving_status(db, po)
    record_audit(
        db,
        ctx=ctx,
        action="delivery.reversed",
        entity_type="delivery_record",
        entity_id=delivery.id,
        before={"status": previous},
        after={"status": delivery.status, "po_status": po.status},
        reason=reason,
    )
    # INV-03 (F3): accepted quantities changed; re-check open invoices on the PO.
    from app.modules.invoices import service as invoices  # local: avoids an import cycle

    db.flush()
    invoices.after_receipt_changed(db, ctx, delivery.purchase_order_id, reason)


def dispute(db: Session, ctx: OrgContext, delivery: DeliveryRecord, reason: str) -> None:
    if delivery.status is not DeliveryStatus.CONFIRMED:
        raise ConflictError(
            "This delivery is already disputed"
            if delivery.status is DeliveryStatus.DISPUTED
            else f"A {delivery.status.value} delivery cannot be disputed"
        )
    delivery.status = DeliveryStatus.DISPUTED
    delivery.status_reason = reason
    record_audit(
        db,
        ctx=ctx,
        action="delivery.disputed",
        entity_type="delivery_record",
        entity_id=delivery.id,
        after={"status": delivery.status},
        reason=reason,
    )
    # INV-03 (F3): accepted quantities changed; re-check open invoices on the PO.
    from app.modules.invoices import service as invoices  # local: avoids an import cycle

    db.flush()
    invoices.after_receipt_changed(db, ctx, delivery.purchase_order_id, reason)
