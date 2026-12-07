"""Exception queue use cases. Findings from deterministic checks become exceptions;
resolutions that change financial facts need finance authority (CLAUDE.md §8.4)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.money import to_json_safe
from app.core.permissions import Permission, Role, has_permission
from app.core.tenancy import OrgContext
from app.modules.audit.models import ActorType
from app.modules.audit.service import record_audit
from app.modules.exceptions.models import (
    OPEN_STATUSES,
    ExceptionSeverity,
    ExceptionStatus,
    WorkException,
)
from app.modules.matching.engine import Finding
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
)
from app.modules.users.models import User

# Resolution codes. "Accepting" codes let the entity proceed despite the finding.
FINANCIAL_CODES = {
    "variance_accepted": {
        "price_variance",
        "quantity_variance",
        "missing_delivery",
        "total_mismatch",
        "line_arithmetic",
        "uom_mismatch",
    },
    "not_a_duplicate": {"duplicate_invoice"},
    "non_po_confirmed": {"missing_po", "po_not_found"},
}
OPERATIONAL_CODES = {
    "duplicate_confirmed": {"duplicate_invoice"},  # the invoice will be rejected
    "resolved_externally": None,  # any type; e.g. supplier sent a correction (then re-match)
    # Statistical flags (AI_OPPORTUNITIES_PLAN.md §2.8) are advisory and never block, so a
    # person may mark them reviewed without finance authority; they then stay quiet.
    "anomaly_reviewed": {"anomaly_price", "anomaly_quantity", "anomaly_split"},
}
ACCEPTING_CODES = frozenset(FINANCIAL_CODES) | {"anomaly_reviewed"}
# Calendar days from creation to due_at (weekends and holidays are not skipped; A-10).
SLA = {"critical": 1, "high": 2, "medium": 3, "low": 5, "info": 10}


class ExceptionRuleError(AppError):
    status_code = 422
    code = "exception_rule_violation"


def load(
    db: Session, ctx: OrgContext, exception_id: uuid.UUID, *, for_update: bool = False
) -> WorkException:
    stmt = select(WorkException).where(
        WorkException.organization_id == ctx.organization_id, WorkException.id == exception_id
    )
    if for_update:
        stmt = stmt.with_for_update()
    exc = db.scalars(stmt).one_or_none()
    if exc is None or (ctx.is_project_scoped and exc.project_id not in ctx.project_ids):
        raise NotFoundError("Exception not found")
    return exc


def for_entity(
    db: Session, organization_id: uuid.UUID, entity_type: str, entity_id: uuid.UUID
) -> list[WorkException]:
    return list(
        db.scalars(
            select(WorkException)
            .where(
                WorkException.organization_id == organization_id,
                WorkException.entity_type == entity_type,
                WorkException.entity_id == entity_id,
            )
            .order_by(WorkException.created_at)
        )
    )


def accepted_fingerprints(
    db: Session, organization_id: uuid.UUID, entity_type: str, entity_id: uuid.UUID
) -> set[str]:
    """Fingerprints an authorized person accepted (they no longer block)."""
    return {
        e.fingerprint
        for e in for_entity(db, organization_id, entity_type, entity_id)
        if e.status is ExceptionStatus.RESOLVED and e.resolution_code in ACCEPTING_CODES
    }


def sync_findings(
    db: Session,
    *,
    organization_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    findings: Iterable[Finding],
    actor_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
    vendor_id: uuid.UUID | None,
) -> tuple[list[WorkException], list[Finding]]:
    """Reconcile current findings with stored exceptions.

    - same fingerprint still open  -> keep (refresh text)
    - same fingerprint already accepted -> not blocking any more (returned as accepted)
    - open exception no longer found -> auto-resolved "cleared_by_rematch"
    - new finding -> new exception
    Returns (open exceptions, findings covered by an earlier acceptance).
    """
    existing = for_entity(db, organization_id, entity_type, entity_id)
    by_fp_open = {e.fingerprint: e for e in existing if e.status in OPEN_STATUSES}
    accepted_fps = {
        e.fingerprint
        for e in existing
        if e.status is ExceptionStatus.RESOLVED and e.resolution_code in ACCEPTING_CODES
    }
    now = datetime.now(UTC)
    current: list[WorkException] = []
    accepted: list[Finding] = []
    seen: set[str] = set()
    for f in findings:
        fp = f.fingerprint
        seen.add(fp)
        if fp in accepted_fps:
            accepted.append(f)
            continue
        exc = by_fp_open.get(fp)
        if exc is None:
            exc = WorkException(
                organization_id=organization_id,
                entity_type=entity_type,
                entity_id=entity_id,
                exception_type=f.type,
                fingerprint=fp,
                severity=ExceptionSeverity(f.severity),
                status=ExceptionStatus.OPEN,
                blocking=f.blocking,
                project_id=project_id,
                vendor_id=vendor_id,
                due_at=now + timedelta(days=SLA[f.severity]),
                title=f.title,
                description=f.description,
                recommended_action=f.recommended_action,
                evidence_json=to_json_safe(f.evidence),
                amount_at_risk=f.amount_at_risk,
            )
            db.add(exc)
            db.flush()
            record_audit(
                db,
                action="exception.created",
                entity_type="exception",
                entity_id=exc.id,
                organization_id=organization_id,
                actor_type=ActorType.SYSTEM,
                after={
                    "type": f.type,
                    "severity": f.severity,
                    entity_type: entity_id,
                    "title": f.title,
                },
            )
        else:
            exc.title, exc.description = f.title, f.description
            exc.project_id, exc.vendor_id = project_id, vendor_id
        current.append(exc)
    for fp, exc in by_fp_open.items():
        if fp not in seen:
            exc.status = ExceptionStatus.RESOLVED
            exc.resolution_code = "cleared_by_rematch"
            exc.resolution_notes = "No longer present when the checks were re-run."
            exc.resolved_at, exc.resolved_by_user_id = now, actor_id
            record_audit(
                db,
                action="exception.cleared",
                entity_type="exception",
                entity_id=exc.id,
                organization_id=organization_id,
                actor_type=ActorType.SYSTEM,
                after={"resolution_code": "cleared_by_rematch"},
            )
    return current, accepted


def assign(db: Session, ctx: OrgContext, exc: WorkException, user_id: uuid.UUID | None) -> None:
    if exc.status not in OPEN_STATUSES:
        raise ConflictError("Only open exceptions can be assigned")
    if user_id is not None:
        member = db.scalar(
            select(OrganizationMembership.id).where(
                OrganizationMembership.organization_id == ctx.organization_id,
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == MembershipStatus.ACTIVE,
            )
        )
        if member is None:
            raise NotFoundError("User not found in this organization")
        if user_id not in {uid for uid, _, _ in assignees(db, ctx)}:
            raise ConflictError("That person's role cannot work exceptions")
    before = {"assigned_to_user_id": exc.assigned_to_user_id, "status": exc.status}
    exc.assigned_to_user_id = user_id
    # Waiting on the supplier is independent of who owns the follow-up (INV-14).
    if exc.status is not ExceptionStatus.WAITING_EXTERNAL:
        exc.status = ExceptionStatus.ASSIGNED if user_id else ExceptionStatus.OPEN
    record_audit(
        db,
        ctx=ctx,
        action="exception.assigned",
        entity_type="exception",
        entity_id=exc.id,
        before=before,
        after={"assigned_to_user_id": user_id, "status": exc.status},
    )


def set_waiting(db: Session, ctx: OrgContext, exc: WorkException, note: str) -> None:
    if exc.status not in OPEN_STATUSES:
        raise ConflictError("Only open exceptions can be updated")
    exc.status = ExceptionStatus.WAITING_EXTERNAL
    record_audit(
        db,
        ctx=ctx,
        action="exception.waiting_external",
        entity_type="exception",
        entity_id=exc.id,
        reason=note,
    )


def resolve(
    db: Session, ctx: OrgContext, exc: WorkException, code: str, notes: str
) -> dict[str, Any]:
    if exc.status not in OPEN_STATUSES:
        raise ConflictError("This exception is already closed")
    if code in FINANCIAL_CODES:
        if exc.exception_type not in FINANCIAL_CODES[code]:
            raise ExceptionRuleError(f"'{code}' does not apply to a {exc.exception_type} exception")
        if not ctx.can(Permission.EXCEPTIONS_ACCEPT_FINANCIAL):
            record_audit(
                db,
                ctx=ctx,
                action="exception.resolution_denied",
                entity_type="exception",
                entity_id=exc.id,
                after={"code": code},
            )
            db.commit()
            raise PermissionDeniedError(
                "Accepting this exception changes financial facts and needs finance authority"
            )
    elif code in OPERATIONAL_CODES:
        allowed = OPERATIONAL_CODES[code]
        if allowed is not None and exc.exception_type not in allowed:
            raise ExceptionRuleError(f"'{code}' does not apply to a {exc.exception_type} exception")
    else:
        raise ExceptionRuleError(f"Unknown resolution code '{code}'")
    before = {"status": exc.status}
    exc.status = ExceptionStatus.RESOLVED
    exc.resolution_code, exc.resolution_notes = code, notes
    exc.resolved_at, exc.resolved_by_user_id = datetime.now(UTC), ctx.user_id
    record_audit(
        db,
        ctx=ctx,
        action="exception.resolved",
        entity_type="exception",
        entity_id=exc.id,
        before=before,
        after={"status": exc.status, "resolution_code": code, "exception_type": exc.exception_type},
        reason=notes,
    )
    return {"code": code, "entity_type": exc.entity_type, "entity_id": exc.entity_id}


# --- Assignees and supplier clarification (completion pass) -------------------------------------


def assignees(db: Session, ctx: OrgContext) -> list[tuple[uuid.UUID, str, Role]]:
    """Active members whose role can work exceptions (only they may be assigned)."""
    rows = db.execute(
        select(User.id, User.full_name, OrganizationMembership.role)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .where(
            OrganizationMembership.organization_id == ctx.organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
        )
        .order_by(User.full_name)
    ).all()
    return [
        (uid, name, Role(role))
        for uid, name, role in rows
        if has_permission(Role(role), Permission.EXCEPTIONS_RESOLVE)
    ]


@dataclass(frozen=True)
class SupplierDraft:
    recipient: str | None
    subject: str
    body: str


# Problems the supplier can help with, and what we ask them (INV-22). Anything else is
# internal (a cancelled/closed PO, an inactive vendor record, an overdue approval) and
# is not offered as a supplier message.
_SUPPLIER_ASKS = {
    "quantity_variance": "Please confirm the quantity delivered, or send a corrected invoice "
    "for the quantity we have received so far.",
    "missing_delivery": "We have no confirmed delivery for the items billed. Please send the "
    "signed delivery ticket or proof of delivery, or tell us when the goods will arrive.",
    "price_variance": "Please confirm the agreed unit price, or send a corrected invoice at "
    "the purchase order price.",
    "missing_po": "Please tell us which purchase order this invoice relates to.",
    "po_not_found": "Please confirm the purchase order number shown on the invoice.",
    "duplicate_invoice": "Please confirm whether this duplicates an invoice already sent.",
    "unknown_vendor": "Please confirm your company's legal name and remit-to details.",
    "vendor_mismatch": "Please confirm the purchase order number this invoice belongs to.",
    "total_mismatch": "Please check the invoice totals and send a corrected invoice if needed.",
    "line_arithmetic": "Please check the line amounts and send a corrected invoice if needed.",
    "uom_mismatch": "Please confirm the unit of measure billed, or send a corrected invoice in "
    "the unit on our purchase order.",
    "currency_mismatch": "Please send the invoice in the currency of our purchase order.",
    "unmatched_line": "Please tell us which purchase order item this line relates to.",
}
# Supplier-facing wording: internal remarks in the finding text are not sent.
_SUPPLIER_FINDINGS = {
    "missing_po": "The invoice does not show a purchase order number.",
    "po_not_found": "The purchase order number on the invoice does not match our records.",
    "unknown_vendor": "We could not match the company on this invoice to our supplier records.",
    "vendor_mismatch": "The purchase order referenced on this invoice was not issued to your "
    "company.",
}


def supplier_contact_allowed(exc: WorkException) -> bool:
    return exc.entity_type == "invoice" and exc.exception_type in _SUPPLIER_ASKS


def ensure_supplier_contact_allowed(exc: WorkException) -> None:
    if not supplier_contact_allowed(exc):
        raise ExceptionRuleError(
            "This is an internal problem the supplier cannot fix; resolve it with the team "
            "(for example procurement or the site) instead"
        )


def supplier_draft(db: Session, exc: WorkException) -> SupplierDraft:
    """Rule-based template (no AI): what we found, the evidence, and what we need."""
    from app.modules.invoices.models import Invoice
    from app.modules.purchase_orders.models import PurchaseOrder
    from app.modules.vendors.models import Vendor

    vendor = (
        db.scalars(
            select(Vendor).where(
                Vendor.organization_id == exc.organization_id, Vendor.id == exc.vendor_id
            )
        ).one_or_none()
        if exc.vendor_id
        else None
    )
    inv = (
        db.scalars(
            select(Invoice).where(
                Invoice.organization_id == exc.organization_id, Invoice.id == exc.entity_id
            )
        ).one_or_none()
        if exc.entity_type == "invoice"
        else None
    )
    po = (
        db.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.organization_id == exc.organization_id,
                PurchaseOrder.id == inv.purchase_order_id,
            )
        ).one_or_none()
        if inv and inv.purchase_order_id
        else None
    )
    org = db.get_one(Organization, exc.organization_id)
    ref = f"invoice {inv.invoice_number}" if inv else "your recent document"
    # Never quote another vendor's PO number to this supplier.
    po_ref = f" (our PO {po.po_number})" if po and exc.exception_type != "vendor_mismatch" else ""
    ask = _SUPPLIER_ASKS.get(
        exc.exception_type,
        "Please review the details below and reply with a correction or confirmation.",
    )
    finding = _SUPPLIER_FINDINGS.get(exc.exception_type, exc.description)
    body = (
        f"Hello{' ' + vendor.contact_name if vendor and vendor.contact_name else ''},\n\n"
        f"We are reviewing {ref}{po_ref} and found the following:\n\n"
        f"  {exc.title}\n  {finding}\n\n"
        f"{ask}\n\n"
        f"Thank you,\nAccounts Payable, {org.name}"
    )
    subject = " ".join(f"Question about {ref}{po_ref}".split())  # single line
    return SupplierDraft(
        recipient=vendor.contact_email if vendor else None,
        subject=subject[:300],
        body=body,
    )


def contact_supplier(
    db: Session, ctx: OrgContext, exc: WorkException, recipient: str, subject: str, body: str
) -> uuid.UUID:
    from app.modules.notifications import service as notifications
    from app.modules.notifications.models import Communication

    if exc.status not in OPEN_STATUSES:
        raise ConflictError("Only open exceptions can be updated")
    recent = db.scalar(
        select(Communication.id).where(
            Communication.organization_id == exc.organization_id,
            Communication.related_entity_id == exc.id,
            Communication.recipient == recipient,
            Communication.subject == subject,
            Communication.created_at >= datetime.now(UTC) - timedelta(minutes=10),
        )
    )
    if recent is not None:
        return recent  # double submit: never send the same message twice
    comm = notifications.queue_email(
        db,
        organization_id=exc.organization_id,
        recipient=recipient,
        subject=subject,
        body=body,
        related_entity_type="exception",
        related_entity_id=exc.id,
    )
    exc.status = ExceptionStatus.WAITING_EXTERNAL
    record_audit(
        db,
        ctx=ctx,
        action="exception.supplier_contacted",
        entity_type="exception",
        entity_id=exc.id,
        after={"communication_id": comm.id, "recipient": recipient, "subject": subject},
    )
    return comm.id
