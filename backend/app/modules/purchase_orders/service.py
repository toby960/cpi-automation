"""Purchase order use cases. Every state change goes through rules.ensure_transition,
is audited, and happens in one transaction."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crud import check_version
from app.core.errors import AppError, NotFoundError
from app.core.money import line_total, quantize_amount, to_json_safe
from app.core.sequences import next_number
from app.core.tenancy import OrgContext
from app.modules.approvals import service as approvals
from app.modules.approvals.models import ApprovalEntity, ApprovalRequest, RequestStatus
from app.modules.audit.models import AuditLog
from app.modules.audit.service import record_audit
from app.modules.cost_codes.models import CostCode
from app.modules.materials.models import Material
from app.modules.organizations.models import Organization
from app.modules.projects.access import (
    can_access_project,
    ensure_open_for_purchasing,
    ensure_project_access,
)
from app.modules.projects.models import Project
from app.modules.purchase_orders import rules
from app.modules.purchase_orders.models import (
    POStatus,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderVersion,
)
from app.modules.purchase_orders.schemas import POLineIn
from app.modules.receiving.models import COUNTED_STATUSES, DeliveryLine, DeliveryRecord
from app.modules.receiving.rules import LineOutcome, LineReceipt, po_receipt_state, summarize
from app.modules.vendors.models import Vendor, VendorStatus

S = POStatus


class PORuleError(AppError):
    status_code = 422
    code = "business_rule_violation"


def now() -> datetime:
    return datetime.now(UTC)


# --- Loading --------------------------------------------------------------------------------


def load_po(
    db: Session, ctx: OrgContext, po_id: uuid.UUID, *, for_update: bool = False
) -> PurchaseOrder:
    stmt = select(PurchaseOrder).where(
        PurchaseOrder.organization_id == ctx.organization_id, PurchaseOrder.id == po_id
    )
    if for_update:
        stmt = stmt.with_for_update()
    po = db.scalars(stmt).one_or_none()
    if po is None:
        raise NotFoundError("Purchase order not found")
    ensure_project_access(ctx, po.project_id)
    return po


def lines_of(db: Session, po: PurchaseOrder) -> list[PurchaseOrderLine]:
    return list(
        db.scalars(
            select(PurchaseOrderLine)
            .where(
                PurchaseOrderLine.organization_id == po.organization_id,
                PurchaseOrderLine.purchase_order_id == po.id,
            )
            .order_by(PurchaseOrderLine.line_number)
        )
    )


def receipts_for(
    db: Session, po: PurchaseOrder, lines: list[PurchaseOrderLine]
) -> dict[uuid.UUID, LineReceipt]:
    rows = db.execute(
        select(DeliveryLine)
        .join(DeliveryRecord, DeliveryRecord.id == DeliveryLine.delivery_record_id)
        .where(
            DeliveryRecord.organization_id == po.organization_id,
            DeliveryRecord.purchase_order_id == po.id,
            DeliveryRecord.status.in_(COUNTED_STATUSES),
        )
    ).scalars()
    outcomes: dict[uuid.UUID, list[LineOutcome]] = defaultdict(list)
    for dl in rows:
        outcomes[dl.purchase_order_line_id].append(
            LineOutcome(
                dl.quantity_delivered,
                dl.quantity_accepted,
                dl.quantity_damaged,
                dl.quantity_rejected,
            )
        )
    return {
        ln.id: summarize(ln.quantity_ordered, ln.quantity_cancelled, outcomes[ln.id])
        for ln in lines
    }


# --- Validation of references -----------------------------------------------------------------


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


def _vendor(db: Session, ctx: OrgContext, vendor_id: uuid.UUID) -> Vendor:
    vendor = db.scalars(
        select(Vendor).where(Vendor.organization_id == ctx.organization_id, Vendor.id == vendor_id)
    ).one_or_none()
    if vendor is None:
        raise NotFoundError("Vendor not found")
    if vendor.status is not VendorStatus.ACTIVE or not vendor.approved_vendor:
        raise PORuleError("Purchase orders can only be issued to active, approved vendors")
    return vendor


def _check_line_refs(db: Session, ctx: OrgContext, lines: list[POLineIn]) -> None:
    material_ids = {ln.material_id for ln in lines if ln.material_id}
    cost_code_ids = {ln.cost_code_id for ln in lines if ln.cost_code_id}
    if material_ids:
        found = set(
            db.scalars(
                select(Material.id).where(
                    Material.organization_id == ctx.organization_id, Material.id.in_(material_ids)
                )
            )
        )
        if found != material_ids:
            raise NotFoundError("Material not found")
    if cost_code_ids:
        found = set(
            db.scalars(
                select(CostCode.id).where(
                    CostCode.organization_id == ctx.organization_id,
                    CostCode.id.in_(cost_code_ids),
                    CostCode.active.is_(True),
                )
            )
        )
        if found != cost_code_ids:
            raise NotFoundError("Cost code not found or inactive")


def _apply_lines(
    db: Session,
    ctx: OrgContext,
    po: PurchaseOrder,
    lines_in: list[POLineIn],
    existing: list[PurchaseOrderLine],
    receipts: dict[uuid.UUID, LineReceipt] | None = None,
) -> list[PurchaseOrderLine]:
    """Replace a PO's lines. Existing lines are matched by id; lines with receipts
    cannot be removed or reduced below the accepted quantity."""
    _check_line_refs(db, ctx, lines_in)
    by_id = {ln.id: ln for ln in existing}
    receipts = receipts or {}
    kept: set[uuid.UUID] = set()
    result: list[PurchaseOrderLine] = []
    for number, li in enumerate(lines_in, start=1):
        if li.id is not None:
            line = by_id.get(li.id)
            if line is None:
                raise NotFoundError("Purchase order line not found")
            kept.add(line.id)
            accepted = receipts.get(line.id)
            if accepted and li.quantity_ordered < accepted.accepted:
                raise PORuleError(
                    f"Line {number}: quantity cannot be reduced below the "
                    f"{accepted.accepted} already accepted"
                )
            if accepted and accepted.delivered > 0 and li.unit_of_measure != line.unit_of_measure:
                raise PORuleError(f"Line {number}: unit cannot change after receiving started")
        else:
            line = PurchaseOrderLine(organization_id=po.organization_id, purchase_order_id=po.id)
            db.add(line)
        line.line_number = number
        line.material_id = li.material_id
        line.description = li.description
        line.quantity_ordered = li.quantity_ordered
        line.unit_of_measure = li.unit_of_measure
        line.unit_price = li.unit_price
        line.line_total = line_total(li.quantity_ordered, li.unit_price)
        line.cost_code_id = li.cost_code_id
        line.expected_delivery_date = li.expected_delivery_date
        line.notes = li.notes
        if line.quantity_cancelled is None:
            line.quantity_cancelled = Decimal("0")
        result.append(line)
    for line in existing:
        if line.id not in kept:
            if receipts.get(line.id) and receipts[line.id].delivered > 0:
                raise PORuleError(f"Line {line.line_number} has deliveries and cannot be removed")
            db.delete(line)
    db.flush()  # (po, line_number) uniqueness is DEFERRABLE, checked at commit
    return result


def _recompute_totals(po: PurchaseOrder, lines: list[PurchaseOrderLine]) -> None:
    po.subtotal = quantize_amount(sum((ln.line_total for ln in lines), Decimal("0")))
    po.total_amount = quantize_amount(po.subtotal + po.tax_amount + po.shipping_amount)


def snapshot(po: PurchaseOrder, lines: list[PurchaseOrderLine]) -> dict[str, Any]:
    header = {
        c: getattr(po, c)
        for c in (
            "po_number",
            "status",
            "project_id",
            "vendor_id",
            "order_date",
            "expected_delivery_date",
            "delivery_address",
            "currency",
            "subtotal",
            "tax_amount",
            "shipping_amount",
            "total_amount",
            "payment_terms",
            "notes",
            "revision",
        )
    }
    header["lines"] = [
        {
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
            )
        }
        for ln in lines
    ]
    encoded: dict[str, Any] = to_json_safe(header)
    return encoded


def _audit(
    db: Session,
    ctx: OrgContext,
    po: PurchaseOrder,
    action: str,
    *,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str | None = None,
) -> None:
    record_audit(
        db,
        ctx=ctx,
        action=action,
        entity_type="purchase_order",
        entity_id=po.id,
        before=before,
        after=after,
        reason=reason,
    )


def _set_status(po: PurchaseOrder, target: POStatus) -> POStatus:
    previous = po.status
    if previous is target:
        raise rules.InvalidTransitionError(
            f"The purchase order is already {target.value.replace('_', ' ')}"
        )
    rules.ensure_transition(previous, target)
    po.status = target
    po.version += 1
    return previous


# --- Use cases ------------------------------------------------------------------------------


def create(
    db: Session,
    ctx: OrgContext,
    *,
    project_id: uuid.UUID,
    vendor_id: uuid.UUID,
    order_date: date | None,
    header: dict[str, Any],
    lines_in: list[POLineIn],
) -> PurchaseOrder:
    _project(db, ctx, project_id)
    vendor = _vendor(db, ctx, vendor_id)
    org = db.get_one(Organization, ctx.organization_id)
    po = PurchaseOrder(
        organization_id=ctx.organization_id,
        po_number=next_number(db, ctx.organization_id, "PO"),
        project_id=project_id,
        vendor_id=vendor_id,
        status=S.DRAFT,
        order_date=order_date or now().date(),
        currency=org.default_currency,
        payment_terms=header.get("payment_terms") or vendor.payment_terms,
        expected_delivery_date=header.get("expected_delivery_date"),
        delivery_address=header.get("delivery_address"),
        notes=header.get("notes"),
        tax_amount=header.get("tax_amount", Decimal("0")),
        shipping_amount=header.get("shipping_amount", Decimal("0")),
        created_by_user_id=ctx.user_id,
        revision=1,
        version=1,
    )
    _recompute_totals(po, [])  # DB CHECK: total = subtotal + tax + shipping, at every write
    db.add(po)
    db.flush()
    lines = _apply_lines(db, ctx, po, lines_in, [])
    _recompute_totals(po, lines)
    db.flush()
    _audit(db, ctx, po, "purchase_order.created", after=snapshot(po, lines))
    return po


def update_draft(
    db: Session,
    ctx: OrgContext,
    po: PurchaseOrder,
    version: int,
    changes: dict[str, Any],
    lines_in: list[POLineIn] | None,
) -> None:
    check_version(po.version, version)
    if po.status is not S.DRAFT or po.sent_revision is not None:
        raise rules.InvalidTransitionError(
            "Only draft purchase orders can be edited; use a revision (change order) instead"
        )
    lines = lines_of(db, po)
    before = snapshot(po, lines)
    if changes.get("project_id"):
        _project(db, ctx, changes["project_id"])
    if changes.get("vendor_id"):
        _vendor(db, ctx, changes["vendor_id"])
    for key, value in changes.items():
        if key in ("project_id", "vendor_id", "order_date") and value is None:
            continue
        if key in ("tax_amount", "shipping_amount") and value is None:
            value = Decimal("0")
        setattr(po, key, value)
    _recompute_totals(po, lines)
    if lines_in is not None:
        lines = _apply_lines(db, ctx, po, lines_in, lines)
    _recompute_totals(po, lines)
    po.version += 1
    db.flush()
    _audit(db, ctx, po, "purchase_order.updated", before=before, after=snapshot(po, lines))


EDIT_ACTIONS = ("purchase_order.created", "purchase_order.updated", "purchase_order.revised")


def revision_editors(db: Session, po: PurchaseOrder) -> set[uuid.UUID]:
    """Users who created or changed the content (header or lines) of the current revision.

    They cannot approve that revision (APR-06, CLAUDE.md §5.7). Read from the audit trail:
    every create/update/revise row carries the revision it produced in ``after_json``.
    """
    rows = db.execute(
        select(AuditLog.actor_id, AuditLog.after_json).where(
            AuditLog.organization_id == po.organization_id,
            AuditLog.entity_type == "purchase_order",
            AuditLog.entity_id == po.id,
            AuditLog.action.in_(EDIT_ACTIONS),
            AuditLog.actor_id.is_not(None),
        )
    ).all()
    return {
        actor
        for actor, after in rows
        if actor is not None and (after or {}).get("revision") == po.revision
    }


def _open_approval(db: Session, ctx: OrgContext, po: PurchaseOrder) -> None:
    """Start the policy-driven approval for the current revision (Phase 6 engine)."""
    request = approvals.open_request(
        db,
        organization_id=po.organization_id,
        actor=ctx,
        entity_type=ApprovalEntity.PURCHASE_ORDER,
        entity_id=po.id,
        entity_revision=po.revision,
        amount=po.total_amount,
        currency=po.currency,
        project_id=po.project_id,
        # The creator, whoever edited this revision and whoever submits it cannot approve
        # it (CLAUDE.md §5.7, APR-06).
        requested_by=po.created_by_user_id,
        excluded_user_ids={po.created_by_user_id, ctx.user_id} | revision_editors(db, po),
        vendor_approved=bool(
            db.scalar(
                select(Vendor.approved_vendor).where(
                    Vendor.organization_id == po.organization_id, Vendor.id == po.vendor_id
                )
            )
        ),
    )
    snap = request.policy_snapshot_json
    po.approval_policy_json = {**snap, "policy_version": f"{snap['policy_key']} v{snap['version']}"}


def active_request(db: Session, po: PurchaseOrder) -> ApprovalRequest | None:
    return approvals.active_request(db, po.organization_id, ApprovalEntity.PURCHASE_ORDER, po.id)


def submit(db: Session, ctx: OrgContext, po: PurchaseOrder, version: int) -> None:
    check_version(po.version, version)
    if po.status is not S.DRAFT or po.sent_revision is not None:
        # After approval the only way to change a PO is an explicit change order (revise),
        # which snapshots the approved revision first (CLAUDE.md §5.2, PROC-01).
        raise rules.InvalidTransitionError(
            f"Only draft purchase orders can be submitted; a {po.status.value.replace('_', ' ')} "
            "purchase order is changed through a change order (revise)"
        )
    lines = lines_of(db, po)
    missing = [ln.line_number for ln in lines if ln.cost_code_id is None]
    if missing:
        raise PORuleError(f"Every line needs a cost code before submission (lines {missing})")
    if po.total_amount <= 0:
        raise PORuleError("A purchase order must have a positive total")
    _vendor(db, ctx, po.vendor_id)
    _set_status(po, S.PENDING_APPROVAL)
    po.submitted_at = now()
    _open_approval(db, ctx, po)
    _audit(
        db,
        ctx,
        po,
        "purchase_order.submitted",
        after={
            "total_amount": po.total_amount,
            "revision": po.revision,
            "approval_policy": po.approval_policy_json,
        },
    )


def _decide(
    db: Session,
    ctx: OrgContext,
    po: PurchaseOrder,
    version: int,
    decision: str,
    comment: str | None,
) -> None:
    check_version(po.version, version)
    request = active_request(db, po)
    if request is None or po.status is not S.PENDING_APPROVAL:
        raise rules.InvalidTransitionError("This purchase order is not awaiting approval")
    approvals.decide(db, ctx, request, decision, comment)
    if request.status is RequestStatus.PENDING:
        po.version += 1  # a step was recorded; further steps remain


def approve(
    db: Session, ctx: OrgContext, po: PurchaseOrder, version: int, comment: str | None
) -> None:
    _decide(db, ctx, po, version, "approve", comment)


def reject(db: Session, ctx: OrgContext, po: PurchaseOrder, version: int, reason: str) -> None:
    _decide(db, ctx, po, version, "reject", reason)


def _po_for(db: Session, request: ApprovalRequest) -> PurchaseOrder:
    return db.scalars(
        select(PurchaseOrder)
        .where(
            PurchaseOrder.organization_id == request.organization_id,
            PurchaseOrder.id == request.entity_id,
        )
        .with_for_update()
    ).one()


def _on_approved(
    db: Session, ctx: OrgContext, request: ApprovalRequest, comment: str | None
) -> None:
    po = _po_for(db, request)
    _set_status(po, S.APPROVED)
    po.approved_by_user_id, po.approved_at = ctx.user_id, now()
    _audit(
        db,
        ctx,
        po,
        "purchase_order.approved",
        after={
            "revision": po.revision,
            "total_amount": po.total_amount,
            "approval_request_id": request.id,
        },
    )


def _on_rejected(
    db: Session, ctx: OrgContext, request: ApprovalRequest, reason: str | None
) -> None:
    po = _po_for(db, request)
    if po.revision == 1 and po.sent_revision is None:
        _set_status(po, S.DRAFT)  # first approval round: back to draft for editing
        po.status_reason = reason
    else:
        # A rejected change order never reopens the PO for editing: the last approved
        # revision is restored (PROC-01). The reason lives in the version history and the
        # audit trail, not in the PO's own note/status reason (PROC-11).
        _restore_previous_revision(db, ctx, po, reason or "")
    _audit(
        db,
        ctx,
        po,
        "purchase_order.rejected",
        reason=reason,
        after={"revision": po.revision, "status": po.status},
    )


def _restore_previous_revision(
    db: Session, ctx: OrgContext, po: PurchaseOrder, reason: str
) -> None:
    """A change order was rejected: keep the rejected content as a version, then
    restore the last approved content as a *new* revision (history only grows)."""
    lines = lines_of(db, po)
    db.add(
        PurchaseOrderVersion(
            organization_id=po.organization_id,
            purchase_order_id=po.id,
            revision=po.revision,
            snapshot_json=snapshot(po, lines),
            change_reason=f"Rejected change order: {reason}",
            created_by_user_id=ctx.user_id,
        )
    )
    approved = db.scalars(
        select(PurchaseOrderVersion).where(
            PurchaseOrderVersion.purchase_order_id == po.id,
            PurchaseOrderVersion.revision == po.revision - 1,
        )
    ).one_or_none()
    if approved is None:
        raise PORuleError("No previously approved revision exists to restore")
    snap = approved.snapshot_json
    lines_in = [
        POLineIn.model_validate({k: v for k, v in ln.items() if k in POLineIn.model_fields})
        for ln in snap["lines"]
    ]
    for key in ("expected_delivery_date", "delivery_address", "payment_terms", "notes"):
        setattr(po, key, snap.get(key))
    po.tax_amount = Decimal(snap["tax_amount"])
    po.shipping_amount = Decimal(snap["shipping_amount"])
    _recompute_totals(po, lines)
    lines = _apply_lines(db, ctx, po, lines_in, lines, receipts_for(db, po, lines))
    _recompute_totals(po, lines)
    restored = POStatus(snap["status"])
    if restored not in rules.REVISABLE:
        raise PORuleError("Cannot restore the previous revision")
    po.revision += 1
    po.status = restored  # rollback to the pre-change-order state (a REVISABLE status)
    po.status_reason = None
    po.version += 1
    _sync_receiving_status(db, po)


def send(db: Session, ctx: OrgContext, po: PurchaseOrder, version: int) -> None:
    """Mark as sent to the vendor (dispatch by email arrives in Phase 7)."""
    check_version(po.version, version)
    _set_status(po, S.SENT)
    po.sent_at, po.sent_revision = now(), po.revision
    _sync_receiving_status(db, po)
    _audit(db, ctx, po, "purchase_order.sent", after={"revision": po.revision})


ACKNOWLEDGEABLE = frozenset({S.SENT, S.ACKNOWLEDGED, S.PARTIALLY_RECEIVED, S.FULLY_RECEIVED})


def acknowledge(
    db: Session, ctx: OrgContext, po: PurchaseOrder, version: int, vendor_reference: str | None
) -> None:
    """Record the vendor's acknowledgement of the sent revision, once per sending.

    Acknowledgement is a fact about the vendor, not a receiving state: a PO that already
    has receipts keeps its receiving-derived status (PROC-10)."""
    check_version(po.version, version)
    if po.status not in ACKNOWLEDGEABLE:
        raise rules.InvalidTransitionError(
            f"A {po.status.value.replace('_', ' ')} purchase order cannot be acknowledged"
        )
    if (
        po.acknowledged_at is not None
        and po.sent_at is not None
        and (po.acknowledged_at >= po.sent_at)
    ):
        raise rules.InvalidTransitionError(
            "The vendor has already acknowledged this purchase order"
        )
    before = {"vendor_reference": po.vendor_reference, "acknowledged_at": po.acknowledged_at}
    po.acknowledged_at, po.vendor_reference = now(), vendor_reference
    if po.status is S.SENT:
        _set_status(po, S.ACKNOWLEDGED)
    else:
        po.version += 1
    _audit(
        db,
        ctx,
        po,
        "purchase_order.acknowledged",
        before=before,
        after={"vendor_reference": vendor_reference, "revision": po.sent_revision},
    )


def revise(
    db: Session,
    ctx: OrgContext,
    po: PurchaseOrder,
    version: int,
    *,
    reason: str,
    header: dict[str, Any],
    lines_in: list[POLineIn],
) -> None:
    """Change order: snapshot the current revision, apply changes, require re-approval."""
    check_version(po.version, version)
    if po.status not in rules.REVISABLE:
        raise rules.InvalidTransitionError(f"A {po.status.value} purchase order cannot be revised")
    lines = lines_of(db, po)
    receipts = receipts_for(db, po, lines)
    before = snapshot(po, lines)
    for key in (
        "expected_delivery_date",
        "delivery_address",
        "payment_terms",
        "notes",
        "tax_amount",
        "shipping_amount",
    ):
        setattr(po, key, header[key])
    _recompute_totals(po, lines)  # keep the DB total CHECK satisfied at the next flush
    lines = _apply_lines(db, ctx, po, lines_in, lines, receipts)
    _recompute_totals(po, lines)
    if _content(snapshot(po, lines)) == _content(before):
        raise PORuleError("The change order makes no changes to the purchase order")
    # Snapshot the previous revision only once the change is known to be valid.
    db.add(
        PurchaseOrderVersion(
            organization_id=po.organization_id,
            purchase_order_id=po.id,
            revision=po.revision,
            snapshot_json=before,
            change_reason=reason,
            created_by_user_id=ctx.user_id,
        )
    )
    po.revision += 1
    _set_status(po, S.PENDING_APPROVAL)
    po.submitted_at, po.approved_at, po.approved_by_user_id = now(), None, None
    _open_approval(db, ctx, po)
    db.flush()
    _audit(
        db,
        ctx,
        po,
        "purchase_order.revised",
        before=before,
        after=snapshot(po, lines),
        reason=reason,
    )


def _content(snap: dict[str, Any]) -> dict[str, Any]:
    """The commercial content of a snapshot (what a change order can change), with amounts
    compared as numbers ("0" == "0.00")."""
    money = ("subtotal", "tax_amount", "shipping_amount", "total_amount")
    return {
        k: (Decimal(v) if k in money and v is not None else v)
        for k, v in snap.items()
        if k not in ("status", "revision", "po_number")
    }


def cancel(db: Session, ctx: OrgContext, po: PurchaseOrder, version: int, reason: str) -> None:
    check_version(po.version, version)
    receipts = receipts_for(db, po, lines_of(db, po))
    if any(r.delivered > 0 for r in receipts.values()):
        raise PORuleError("Goods have been received; close the purchase order instead")
    _set_status(po, S.CANCELLED)
    po.cancelled_at, po.status_reason = now(), reason
    approvals.cancel_active(
        db,
        ctx,
        po.organization_id,
        ApprovalEntity.PURCHASE_ORDER,
        po.id,
        "Purchase order cancelled",
    )
    _audit(db, ctx, po, "purchase_order.cancelled", reason=reason)


def close(db: Session, ctx: OrgContext, po: PurchaseOrder, version: int, reason: str) -> None:
    check_version(po.version, version)
    _set_status(po, S.CLOSED)
    po.closed_at, po.status_reason = now(), reason
    _audit(db, ctx, po, "purchase_order.closed", reason=reason)


def _sync_receiving_status(db: Session, po: PurchaseOrder) -> None:
    """Derive received / partially received from delivery records (never stored counts)."""
    if po.status not in (S.SENT, S.ACKNOWLEDGED, S.PARTIALLY_RECEIVED, S.FULLY_RECEIVED):
        return
    receipts = receipts_for(db, po, lines_of(db, po))
    any_received, all_received = po_receipt_state(receipts)
    base = S.ACKNOWLEDGED if po.acknowledged_at else S.SENT
    target = rules.receiving_status(base, any_received, all_received)
    if target is not po.status:
        rules.ensure_transition(po.status, target)
        po.status = target
        po.version += 1


sync_receiving_status = _sync_receiving_status


approvals.register_handlers(ApprovalEntity.PURCHASE_ORDER, _on_approved, _on_rejected)
