"""Accounting export use cases (Phase 8, CLAUDE.md §5.1, §9.4, scenario 9).

Flow: approved -> (mapping validation) -> ready_for_export -> export job -> exported.

* Only an approved invoice can be prepared, and only when every mapping is valid.
* An invoice becomes ``exported`` only after the provider returns an external reference.
* One sync event per invoice with a fixed idempotency key. Before any retry the worker
  asks the provider whether a bill with that key already exists (reconciliation), so a
  timeout after the provider received the bill never produces a second bill.
* No payment is initiated; bills are created in the accounting system only.
"""

from __future__ import annotations

import csv
import io
import logging
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crud import check_version
from app.core.csvutil import csv_safe
from app.core.errors import AppError, ConflictError, PermissionDeniedError
from app.core.money import quantize_amount, to_json_safe
from app.core.tenancy import OrgContext
from app.modules.accounting.models import (
    ACTIVE_SYNC_STATUSES,
    ConnectionStatus,
    IntegrationConnection,
    IntegrationSyncEvent,
    SyncStatus,
)
from app.modules.accounting.providers import (
    CAPABILITIES,
    AccountingPermanentError,
    AccountingProvider,
    AccountingTransientError,
)
from app.modules.audit.models import ActorType, AuditLog
from app.modules.audit.service import record_audit
from app.modules.cost_codes.models import CostCode
from app.modules.invoices import service as invoices
from app.modules.invoices.models import Invoice, InvoiceLine, InvoiceStatus
from app.modules.notifications import service as notifications
from app.modules.projects.models import Project
from app.modules.purchase_orders.models import PurchaseOrder, PurchaseOrderLine
from app.modules.users.models import User
from app.modules.vendors.models import Vendor, VendorStatus
from app.workers import queue
from app.workers.models import Job, JobStatus

logger = logging.getLogger("app.accounting")
EXPORT_JOB = "accounting.export"
KIND = "accounting"
ZERO = Decimal("0")
GL_KEY = "gl_account"


class ExportRuleError(AppError):
    status_code = 409
    code = "export_not_allowed"


class MappingIncompleteError(AppError):
    status_code = 422
    code = "accounting_mapping_incomplete"


class MappingChangedError(AppError):
    status_code = 422
    code = "accounting_mapping_changed"


class DuplicateReferenceError(AppError):
    status_code = 409
    code = "external_reference_in_use"


# A sync event still "sending"/"pending" with no queued or running job for this long is
# treated as stuck: it may be retried (reconciling first) or abandoned (ACC-04).
STUCK_AFTER = timedelta(minutes=30)


def now() -> datetime:
    return datetime.now(UTC)


# --- Connection -------------------------------------------------------------------------------


def connection(db: Session, organization_id: uuid.UUID) -> IntegrationConnection:
    conn = db.scalars(
        select(IntegrationConnection).where(
            IntegrationConnection.organization_id == organization_id,
            IntegrationConnection.kind == KIND,
        )
    ).one_or_none()
    if conn is None:
        conn = IntegrationConnection(
            organization_id=organization_id,
            kind=KIND,
            provider=get_settings().accounting_provider.value,
            status=ConnectionStatus.ACTIVE,
            configuration_json={},
        )
        db.add(conn)
        db.flush()
    return conn


def set_provider(db: Session, ctx: OrgContext, provider: str) -> IntegrationConnection:
    if provider not in CAPABILITIES:
        raise MappingIncompleteError(f"Unknown accounting provider '{provider}'")
    conn = connection(db, ctx.organization_id)
    if conn.provider == provider:
        return conn
    in_flight = db.scalar(
        select(func.count(IntegrationSyncEvent.id)).where(
            IntegrationSyncEvent.organization_id == ctx.organization_id,
            IntegrationSyncEvent.status.in_(ACTIVE_SYNC_STATUSES),
        )
    )
    if in_flight:
        raise ConflictError(
            f"{in_flight} export(s) are still in progress or unresolved; finish them first"
        )
    before = conn.provider
    conn.provider = provider
    conn.status, conn.last_error_safe = ConnectionStatus.ACTIVE, None
    record_audit(
        db,
        ctx=ctx,
        action="accounting.provider_changed",
        entity_type="integration_connection",
        entity_id=conn.id,
        before={"provider": before},
        after={"provider": provider},
    )
    return conn


# --- Mapping and canonical payload ------------------------------------------------------------


@dataclass(frozen=True)
class MappingChange:
    """A change to the vendor accounting ID or a used cost code's GL account after the
    invoice was approved (TRIAGE decision 5 / ACC-01)."""

    kind: str  # "vendor" | "cost_code"
    code: str
    changed_by: uuid.UUID | None
    changed_by_name: str | None
    changed_at: datetime
    before: Any
    after: Any

    def describe(self) -> str:
        what = (
            f"Vendor {self.code} accounting ID"
            if self.kind == "vendor"
            else f"Cost code {self.code} GL account"
        )
        who = self.changed_by_name or "the system"
        return (
            f"{what} changed after approval ({self.before or 'none'} -> {self.after or 'none'}, "
            f"by {who}). A different user must re-confirm the mapping by preparing the export "
            "again with confirm_mapping_changes."
        )


@dataclass
class Preview:
    payload: dict[str, Any]
    issues: list[str] = field(default_factory=list)
    mapping_changes: list[MappingChange] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues and not self.mapping_changes

    @property
    def all_issues(self) -> list[str]:
        return self.issues + [c.describe() for c in self.mapping_changes]


def gl_account(code: CostCode | None) -> str | None:
    if code is None:
        return None
    value = (code.external_mapping_json or {}).get(GL_KEY)
    return str(value).strip() or None if value else None


def build_preview(db: Session, inv: Invoice) -> Preview:
    """Deterministic canonical bill payload + every reason it cannot be exported yet."""
    org_id = inv.organization_id
    issues: list[str] = []
    vendor = (
        db.scalars(
            select(Vendor).where(Vendor.organization_id == org_id, Vendor.id == inv.vendor_id)
        ).one_or_none()
        if inv.vendor_id
        else None
    )
    if vendor is None:
        issues.append("The invoice has no vendor.")
    else:
        if not vendor.external_accounting_id:
            issues.append(f"Vendor {vendor.vendor_code} has no accounting vendor ID mapped.")
        if vendor.status is not VendorStatus.ACTIVE:
            issues.append(f"Vendor {vendor.vendor_code} is {vendor.status.value}.")
    project = db.get(Project, inv.project_id) if inv.project_id is not None else None
    po = db.get(PurchaseOrder, inv.purchase_order_id) if inv.purchase_order_id else None
    if project is None and po is not None:
        project = db.get(Project, po.project_id)

    lines = invoices.lines_of(db, inv)
    po_line_codes = dict(
        db.execute(
            select(PurchaseOrderLine.id, PurchaseOrderLine.cost_code_id).where(
                PurchaseOrderLine.organization_id == org_id,
                PurchaseOrderLine.id.in_(
                    [ln.purchase_order_line_id for ln in lines if ln.purchase_order_line_id]
                ),
            )
        ).all()
    )
    line_codes: dict[uuid.UUID, uuid.UUID | None] = {
        ln.id: ln.cost_code_id
        or (po_line_codes.get(ln.purchase_order_line_id) if ln.purchase_order_line_id else None)
        for ln in lines
    }
    code_ids = {c for c in line_codes.values() if c}
    codes = {
        c.id: c
        for c in db.scalars(
            select(CostCode).where(CostCode.organization_id == org_id, CostCode.id.in_(code_ids))
        )
    }
    out_lines: list[dict[str, Any]] = []
    for ln in lines:
        code_id = line_codes[ln.id]
        code = codes.get(code_id) if code_id else None
        account = gl_account(code)
        if code is None:
            issues.append(f"Line {ln.line_number} has no cost code.")
        elif account is None:
            issues.append(f"Cost code {code.code} has no GL account mapped.")
        out_lines.append(_line_payload(ln, code, account))

    if not lines:
        issues.append("The invoice has no lines.")
    lines_total = sum((ln.line_total for ln in lines), ZERO)
    computed = quantize_amount(
        lines_total + inv.tax_amount + inv.shipping_amount - inv.discount_amount
    )
    if computed != inv.total_amount:
        issues.append(
            f"Lines plus tax/shipping/discount ({computed}) do not equal the total "
            f"({inv.total_amount})."
        )
    if inv.total_amount <= ZERO:
        issues.append("Only bills with a positive total can be exported (credit notes: later).")

    payload: dict[str, Any] = to_json_safe(
        {
            "idempotency_key": idempotency_key(inv),
            "bill_number": inv.invoice_number,
            "vendor_ref": vendor.external_accounting_id if vendor else None,
            "vendor_name": vendor.display_name if vendor else None,
            "bill_date": inv.invoice_date.isoformat() if inv.invoice_date else None,
            "due_date": inv.due_date.isoformat() if inv.due_date else None,
            "currency": inv.currency,
            "project_code": project.project_code if project else None,
            "purchase_order_number": po.po_number if po else None,
            "lines": out_lines,
            "tax_amount": inv.tax_amount,
            "shipping_amount": inv.shipping_amount,
            "discount_amount": inv.discount_amount,
            "total_amount": inv.total_amount,
            "memo": f"Invoice {inv.invoice_number}" + (f" / {po.po_number}" if po else ""),
        }
    )
    if inv.invoice_date is None:
        issues.append("The invoice date is missing.")
    changes = mapping_changes_since_approval(db, inv, vendor, list(codes.values()))
    return Preview(payload, issues, changes)


def _last_audit_at(db: Session, inv: Invoice, actions: tuple[str, ...]) -> datetime | None:
    return db.scalar(
        select(func.max(AuditLog.created_at)).where(
            AuditLog.organization_id == inv.organization_id,
            AuditLog.entity_type == "invoice",
            AuditLog.entity_id == inv.id,
            AuditLog.action.in_(actions),
        )
    )


def mapping_changes_since_approval(
    db: Session, inv: Invoice, vendor: Vendor | None, codes: list[CostCode]
) -> list[MappingChange]:
    """Accounting-mapping changes made after the invoice's approval (or after the last
    re-confirmation), from the audit trail. The first assignment of a missing mapping
    (none -> value) is not a change: preparing an unmapped invoice is the normal flow and the
    preparer sees the mapping in the preview."""
    if inv.status not in (InvoiceStatus.APPROVED, InvoiceStatus.READY_FOR_EXPORT):
        return []
    approved_at = _last_audit_at(db, inv, ("invoice.approved",))
    if approved_at is None:
        return []
    confirmed_at = _last_audit_at(db, inv, ("invoice.mapping_change_confirmed",))
    since = max(approved_at, confirmed_at) if confirmed_at else approved_at
    targets: list[tuple[str, uuid.UUID, str, str]] = []
    if vendor is not None:
        targets.append(("vendor", vendor.id, vendor.vendor_code, "external_accounting_id"))
    targets += [("cost_code", c.id, c.code, GL_KEY) for c in codes]
    if not targets:
        return []
    rows = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.organization_id == inv.organization_id,
            AuditLog.created_at > since,
            AuditLog.entity_id.in_([t[1] for t in targets]),
            AuditLog.entity_type.in_(["vendor", "cost_code"]),
        )
        .order_by(AuditLog.created_at)
    ).all()
    by_id = {t[1]: t for t in targets}
    found: list[MappingChange] = []
    for row in rows:
        if row.entity_id is None or row.entity_id not in by_id:
            continue
        kind, _id, code, key = by_id[row.entity_id]
        before, after = _mapping_values(row, key)
        if before is _MISSING or before == after or not before:
            continue  # unrelated field, no change, or first assignment
        found.append(MappingChange(kind, code, row.actor_id, None, row.created_at, before, after))
    if found:
        names: dict[uuid.UUID, str] = {
            uid: name
            for uid, name in db.execute(
                select(User.id, User.full_name).where(
                    User.id.in_({c.changed_by for c in found if c.changed_by})
                )
            ).all()
        }
        found = [
            replace(c, changed_by_name=names.get(c.changed_by) if c.changed_by else None)
            for c in found
        ]
    return found


_MISSING = object()


def _mapping_values(row: AuditLog, key: str) -> tuple[Any, Any]:
    """(before, after) of the mapping value in an audit row, or (_MISSING, _) if the row does
    not touch it. Covers the accounting mapping endpoints and generic vendor/cost-code edits."""
    before, after = row.before_json or {}, row.after_json or {}
    if key in after or key in before:
        return before.get(key), after.get(key)
    if key == GL_KEY and ("external_mapping_json" in after or "external_mapping_json" in before):
        b = (before.get("external_mapping_json") or {}).get(GL_KEY)
        a = (after.get("external_mapping_json") or {}).get(GL_KEY)
        return b, a
    return _MISSING, None


def _line_payload(ln: InvoiceLine, code: CostCode | None, account: str | None) -> dict[str, Any]:
    return {
        "line_number": ln.line_number,
        "description": ln.description,
        "quantity": ln.quantity,
        "unit_of_measure": ln.unit_of_measure,
        "unit_price": ln.unit_price,
        "amount": ln.line_total,
        "cost_code": code.code if code else None,
        "gl_account": account,
    }


def idempotency_key(inv: Invoice) -> str:
    return f"bill:{inv.id}"


def latest_event(db: Session, inv: Invoice) -> IntegrationSyncEvent | None:
    return db.scalars(
        select(IntegrationSyncEvent).where(
            IntegrationSyncEvent.organization_id == inv.organization_id,
            IntegrationSyncEvent.idempotency_key == idempotency_key(inv),
        )
    ).one_or_none()


def job_active(db: Session, event: IntegrationSyncEvent) -> bool:
    status = db.scalar(
        select(Job.status).where(
            Job.organization_id == event.organization_id,
            Job.job_type == EXPORT_JOB,
            Job.idempotency_key == _job_key(event),
        )
    )
    return status in (JobStatus.QUEUED, JobStatus.RUNNING)


def _job_key(event: IntegrationSyncEvent) -> str:
    return f"{event.id}:{event.job_round}"


# --- Prepare / export / manual confirm --------------------------------------------------------


def prepare(
    db: Session,
    ctx: OrgContext,
    inv: Invoice,
    version: int,
    *,
    confirm_mapping_changes: bool = False,
) -> Preview:
    """approved -> ready_for_export. If the accounting mapping changed after approval, a
    user other than whoever changed it must re-confirm (``confirm_mapping_changes``); this is
    also the way to re-confirm an invoice that is already ready for export (ACC-01)."""
    check_version(inv.version, version)
    preview = build_preview(db, inv)
    reconfirm_ready = (
        inv.status is InvoiceStatus.READY_FOR_EXPORT
        and confirm_mapping_changes
        and bool(preview.mapping_changes)
    )
    if inv.status is InvoiceStatus.READY_FOR_EXPORT and preview.mapping_changes:
        if not confirm_mapping_changes:
            _confirm_mapping_changes(db, ctx, inv, preview, False)  # raises with the issues
    elif inv.status is not InvoiceStatus.APPROVED:
        raise ExportRuleError(
            f"Only approved invoices can be prepared for export (this one is {inv.status.value})"
        )
    if preview.issues:
        raise MappingIncompleteError(
            "Fix these before export", details={"issues": preview.all_issues}
        )
    if preview.mapping_changes:
        _confirm_mapping_changes(db, ctx, inv, preview, confirm_mapping_changes)
        preview = build_preview(db, inv)
    if reconfirm_ready:
        inv.version += 1
        return preview
    inv.status = InvoiceStatus.READY_FOR_EXPORT
    inv.version += 1
    record_audit(
        db,
        ctx=ctx,
        action="invoice.ready_for_export",
        entity_type="invoice",
        entity_id=inv.id,
        before={"status": InvoiceStatus.APPROVED},
        after={"status": inv.status, "total_amount": inv.total_amount},
    )
    return preview


def _confirm_mapping_changes(
    db: Session, ctx: OrgContext, inv: Invoice, preview: Preview, confirmed: bool
) -> None:
    changes = preview.mapping_changes
    if not confirmed:
        raise MappingChangedError(
            "The accounting mapping changed after this invoice was approved",
            details={"issues": preview.all_issues},
        )
    if any(c.changed_by == ctx.user_id for c in changes):
        raise PermissionDeniedError(
            "You changed the accounting mapping for this invoice; a different user must "
            "re-confirm it (separation of duties)"
        )
    record_audit(
        db,
        ctx=ctx,
        action="invoice.mapping_change_confirmed",
        entity_type="invoice",
        entity_id=inv.id,
        after={
            "confirmed_by": ctx.user_id,
            "changes": [
                {
                    "kind": c.kind,
                    "code": c.code,
                    "before": c.before,
                    "after": c.after,
                    "changed_by": c.changed_by,
                    "changed_at": c.changed_at,
                }
                for c in changes
            ],
        },
    )
    db.flush()


def _require_exportable(preview: Preview) -> None:
    if preview.issues:
        raise MappingIncompleteError(
            "Fix these before export", details={"issues": preview.all_issues}
        )
    if preview.mapping_changes:
        raise MappingChangedError(
            "The accounting mapping changed after this invoice was approved",
            details={"issues": preview.all_issues},
        )


def request_export(db: Session, ctx: OrgContext, inv: Invoice) -> IntegrationSyncEvent:
    """Queue (or re-queue) the push. Calling it twice never creates a second bill."""
    conn = connection(db, inv.organization_id)
    if not CAPABILITIES[conn.provider].push_bills:
        raise ExportRuleError(
            f"The '{conn.provider}' connection cannot push bills: download the CSV and "
            "record the accounting reference instead"
        )
    event = latest_event(db, inv)
    if inv.status is InvoiceStatus.EXPORTED or (event and event.status is SyncStatus.CONFIRMED):
        raise ExportRuleError("This invoice is already exported")
    if inv.status is not InvoiceStatus.READY_FOR_EXPORT:
        raise ExportRuleError(
            f"Only invoices ready for export can be exported (this one is {inv.status.value})"
        )
    if event is not None and job_active(db, event):
        return event  # already queued or running: idempotent no-op
    preview = build_preview(db, inv)  # revalidate: mappings may have changed since prepare
    _require_exportable(preview)
    if event is None:
        event = IntegrationSyncEvent(
            organization_id=inv.organization_id,
            connection_id=conn.id,
            provider=conn.provider,
            operation="bill.create",
            entity_type="invoice",
            entity_id=inv.id,
            idempotency_key=idempotency_key(inv),
            status=SyncStatus.PENDING,
            attempt_count=0,
            job_round=1,
            request_payload_json=preview.payload,
            requested_by_user_id=ctx.user_id,
        )
        db.add(event)
        db.flush()
        action = "accounting.export_requested"
    else:
        # Retry after a failure or an unresolved timeout. Keep the key and the attempt
        # count so the worker reconciles with the provider before creating anything.
        event.job_round += 1
        if event.status in (SyncStatus.FAILED, SyncStatus.SENDING):
            # FAILED: permanent error or abandoned. SENDING with no live job: the attempt
            # crashed mid-flight. attempt_count > 0 makes the worker reconcile first.
            event.status = SyncStatus.PENDING
        event.request_payload_json = preview.payload
        event.requested_by_user_id = ctx.user_id
        action = "accounting.export_retried"
    queue.enqueue(
        db,
        organization_id=inv.organization_id,
        job_type=EXPORT_JOB,
        idempotency_key=_job_key(event),
        payload={"sync_event_id": str(event.id)},
        max_attempts=5,
    )
    record_audit(
        db,
        ctx=ctx,
        action=action,
        entity_type="invoice",
        entity_id=inv.id,
        after={
            "sync_event_id": event.id,
            "provider": event.provider,
            "idempotency_key": event.idempotency_key,
            "round": event.job_round,
        },
    )
    return event


def manual_confirm(
    db: Session, ctx: OrgContext, inv: Invoice, version: int, external_reference: str
) -> IntegrationSyncEvent:
    """CSV mode: AP imported the bill by hand and records the reference it got."""
    check_version(inv.version, version)
    conn = connection(db, inv.organization_id)
    if not CAPABILITIES[conn.provider].manual_confirmation:
        raise ExportRuleError(
            "Manual confirmation is only available for a CSV connection; the "
            f"'{conn.provider}' connection confirms exports itself"
        )
    if inv.status is not InvoiceStatus.READY_FOR_EXPORT:
        raise ExportRuleError(
            f"Only invoices ready for export can be confirmed (this one is {inv.status.value})"
        )
    event = latest_event(db, inv)
    if event is not None and event.status is SyncStatus.CONFIRMED:
        raise ExportRuleError("This invoice is already exported")
    preview = build_preview(db, inv)
    _require_exportable(preview)  # same checks as an automatic export (ACC-03)
    reference_in_use(db, inv, external_reference)
    if event is None:
        event = IntegrationSyncEvent(
            organization_id=inv.organization_id,
            connection_id=conn.id,
            provider=conn.provider,
            operation="bill.create",
            entity_type="invoice",
            entity_id=inv.id,
            idempotency_key=idempotency_key(inv),
            attempt_count=0,
            job_round=0,
            request_payload_json=preview.payload,
            requested_by_user_id=ctx.user_id,
        )
        db.add(event)
    event.attempt_count += 1
    _confirm(db, event, inv, external_reference, reconciled=False, ctx=ctx, manual=True)
    return event


def reference_in_use(db: Session, inv: Invoice, external_reference: str) -> None:
    """One accounting reference belongs to one bill (ACC-03)."""
    ref = external_reference.strip()
    other = db.scalar(
        select(Invoice.invoice_number).where(
            Invoice.organization_id == inv.organization_id,
            Invoice.id != inv.id,
            func.lower(Invoice.external_accounting_id) == ref.lower(),
        )
    ) or db.scalar(
        select(IntegrationSyncEvent.entity_id).where(
            IntegrationSyncEvent.organization_id == inv.organization_id,
            IntegrationSyncEvent.entity_id != inv.id,
            func.lower(IntegrationSyncEvent.external_id) == ref.lower(),
        )
    )
    if other:
        raise DuplicateReferenceError(
            f"The accounting reference '{ref}' is already recorded for another invoice"
            + (f" ({other})" if isinstance(other, str) else "")
            + "; check the reference in the accounting system"
        )


def is_stuck(db: Session, event: IntegrationSyncEvent, at: datetime | None = None) -> bool:
    """Pending/sending with no live job for ``STUCK_AFTER`` (ACC-04)."""
    if event.status not in (SyncStatus.PENDING, SyncStatus.SENDING) or job_active(db, event):
        return False
    return (at or now()) - event.updated_at >= STUCK_AFTER


def abandon(db: Session, ctx: OrgContext, inv: Invoice, reason: str) -> IntegrationSyncEvent:
    """Mark an unresolved export as failed so it can be retried, switched to CSV or
    confirmed by hand (ACC-04). Never deletes the event or its idempotency key: a later
    automatic retry still asks the provider for an existing bill before creating one."""
    event = latest_event(db, inv)
    if event is None or event.status in (SyncStatus.CONFIRMED, SyncStatus.FAILED):
        raise ExportRuleError("There is no unresolved export to abandon for this invoice")
    if job_active(db, event):
        raise ExportRuleError("The export is queued or running; wait for it to finish")
    if event.status is not SyncStatus.UNKNOWN and not is_stuck(db, event):
        raise ExportRuleError(
            "The export is still in progress; it can be abandoned after "
            f"{int(STUCK_AFTER.total_seconds() // 60)} minutes without activity"
        )
    before = event.status
    event.status = SyncStatus.FAILED
    event.last_error_safe = f"Abandoned by a user: {reason}"[:500]
    record_audit(
        db,
        ctx=ctx,
        action="accounting.export_abandoned",
        entity_type="invoice",
        entity_id=inv.id,
        before={"status": before, "attempts": event.attempt_count},
        after={"status": event.status, "sync_event_id": event.id},
        reason=reason,
    )
    return event


# --- Worker -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class AttemptOutcome:
    status: SyncStatus
    external_id: str | None
    safe_error: str | None
    retryable: bool


def run_export(
    session_scope: Any,
    organization_id: uuid.UUID,
    sync_event_id: uuid.UUID,
    provider: AccountingProvider,
) -> AttemptOutcome:
    """One attempt. Never holds a DB transaction open while calling the provider."""
    with session_scope() as db:
        event = _lock_event(db, organization_id, sync_event_id)
        if event.status is SyncStatus.CONFIRMED:
            return AttemptOutcome(SyncStatus.CONFIRMED, event.external_id, None, False)
        must_reconcile = event.attempt_count > 0
        event.attempt_count += 1
        event.status = SyncStatus.SENDING
        key, payload = event.idempotency_key, dict(event.request_payload_json)
        db.commit()

    external_id: str | None = None
    reconciled = False
    try:
        if must_reconcile:
            external_id = provider.find_bill(organization_id, key)
            reconciled = external_id is not None
        if external_id is None:
            external_id = provider.create_bill(organization_id, key, payload)
        if not external_id:
            raise AccountingTransientError("Provider did not return a reference")
    except AccountingTransientError as exc:
        _record_failure(session_scope, organization_id, sync_event_id, exc, transient=True)
        return AttemptOutcome(SyncStatus.UNKNOWN, None, exc.safe_message, True)
    except AccountingPermanentError as exc:
        _record_failure(session_scope, organization_id, sync_event_id, exc, transient=False)
        return AttemptOutcome(SyncStatus.FAILED, None, exc.safe_message, False)
    except Exception:  # unexpected provider/adapter crash: outcome unknown, reconcile (ACC-04)
        logger.exception("accounting_export_crashed", extra={"sync_event_id": str(sync_event_id)})
        unknown = AccountingTransientError("Unexpected error while contacting the provider")
        _record_failure(session_scope, organization_id, sync_event_id, unknown, transient=True)
        return AttemptOutcome(SyncStatus.UNKNOWN, None, unknown.safe_message, True)

    with session_scope() as db:
        event = _lock_event(db, organization_id, sync_event_id)
        inv = db.scalars(
            select(Invoice)
            .where(Invoice.organization_id == organization_id, Invoice.id == event.entity_id)
            .with_for_update()
        ).one()
        _confirm(db, event, inv, external_id, reconciled=reconciled, ctx=None, manual=False)
        db.commit()
    return AttemptOutcome(SyncStatus.CONFIRMED, external_id, None, False)


def _lock_event(
    db: Session, organization_id: uuid.UUID, sync_event_id: uuid.UUID
) -> IntegrationSyncEvent:
    return db.scalars(
        select(IntegrationSyncEvent)
        .where(
            IntegrationSyncEvent.organization_id == organization_id,
            IntegrationSyncEvent.id == sync_event_id,
        )
        .with_for_update()
    ).one()


def _record_failure(
    session_scope: Any,
    organization_id: uuid.UUID,
    sync_event_id: uuid.UUID,
    exc: AccountingTransientError | AccountingPermanentError,
    *,
    transient: bool,
) -> None:
    with session_scope() as db:
        event = _lock_event(db, organization_id, sync_event_id)
        event.status = SyncStatus.UNKNOWN if transient else SyncStatus.FAILED
        event.last_error_safe = exc.safe_message[:500]
        conn = db.get_one(IntegrationConnection, event.connection_id)
        conn.last_error_safe = event.last_error_safe
        if not transient:
            conn.status = ConnectionStatus.ERROR
        record_audit(
            db,
            organization_id=organization_id,
            actor_type=ActorType.INTEGRATION,
            action="accounting.export_attempt_unknown" if transient else "accounting.export_failed",
            entity_type="invoice",
            entity_id=event.entity_id,
            after={
                "sync_event_id": event.id,
                "attempt": event.attempt_count,
                "error": event.last_error_safe,
            },
        )
        if not transient and event.requested_by_user_id:
            notifications.notify(
                db,
                organization_id=organization_id,
                user_ids=[event.requested_by_user_id],
                kind="export_failed",
                title="Accounting export failed",
                body=event.last_error_safe or "The accounting provider rejected the bill.",
                dedupe_key=f"export-failed:{event.id}:{event.attempt_count}",
                entity_type="invoice",
                entity_id=event.entity_id,
                link=f"/invoices/{event.entity_id}",
            )
        db.commit()


def _confirm(
    db: Session,
    event: IntegrationSyncEvent,
    inv: Invoice,
    external_id: str,
    *,
    reconciled: bool,
    ctx: OrgContext | None,
    manual: bool,
) -> None:
    if inv.status is not InvoiceStatus.READY_FOR_EXPORT:
        # Should not happen (ready_for_export has no other exits); never hide it.
        raise ExportRuleError(f"Invoice is {inv.status.value}; export not recorded")
    event.status = SyncStatus.CONFIRMED
    event.external_id = external_id
    event.reconciled = reconciled
    event.confirmed_at = now()
    event.last_error_safe = None
    conn = db.get_one(IntegrationConnection, event.connection_id)
    conn.last_sync_at, conn.status, conn.last_error_safe = now(), ConnectionStatus.ACTIVE, None
    inv.status = InvoiceStatus.EXPORTED
    inv.external_accounting_id = external_id
    inv.version += 1
    record_audit(
        db,
        ctx=ctx,
        organization_id=inv.organization_id,
        actor_type=ActorType.USER if ctx else ActorType.INTEGRATION,
        action="invoice.exported",
        entity_type="invoice",
        entity_id=inv.id,
        before={"status": InvoiceStatus.READY_FOR_EXPORT},
        after={
            "status": inv.status,
            "external_accounting_id": external_id,
            "provider": event.provider,
            "sync_event_id": event.id,
            "attempts": event.attempt_count,
            "reconciled_existing_bill": reconciled,
            "manual": manual,
        },
    )


# --- CSV ----------------------------------------------------------------------------------------

# One row per bill line. Bill-level amounts (tax, shipping, discount, bill_total) appear only
# on the bill's first line (``line_number`` == first, ``bill_header`` == "Y") and are blank on
# its other lines, so summing a column never double counts (ACC-02). docs/INTEGRATIONS.md.
CSV_COLUMNS = [
    "bill_header",
    "bill_number",
    "vendor_ref",
    "vendor_name",
    "bill_date",
    "due_date",
    "currency",
    "project_code",
    "purchase_order_number",
    "line_number",
    "line_description",
    "cost_code",
    "gl_account",
    "line_amount",
    "tax_amount",
    "shipping_amount",
    "discount_amount",
    "bill_total",
    "idempotency_key",
]


def ready_invoices(db: Session, ctx: OrgContext) -> list[Invoice]:
    return list(
        db.scalars(
            select(Invoice)
            .where(
                Invoice.organization_id == ctx.organization_id,
                Invoice.status == InvoiceStatus.READY_FOR_EXPORT,
            )
            .order_by(Invoice.invoice_date, Invoice.invoice_number)
        )
    )


def build_csv(db: Session, ctx: OrgContext) -> tuple[str, list[uuid.UUID], list[str]]:
    """Rows for every ready invoice whose mapping is still valid. Returns
    (csv_text, included_invoice_ids, skipped_reasons). Does NOT mark anything exported."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    included: list[uuid.UUID] = []
    skipped: list[str] = []
    for inv in ready_invoices(db, ctx):
        preview = build_preview(db, inv)
        if not preview.ok:
            skipped.append(f"{inv.invoice_number}: {preview.all_issues[0]}")
            continue
        p = preview.payload
        for index, line in enumerate(p["lines"]):
            first = index == 0
            writer.writerow(
                [
                    csv_safe(v)
                    for v in (
                        "Y" if first else "N",
                        p["bill_number"],
                        p["vendor_ref"],
                        p["vendor_name"],
                        p["bill_date"],
                        p["due_date"],
                        p["currency"],
                        p["project_code"],
                        p["purchase_order_number"],
                        line["line_number"],
                        line["description"],
                        line["cost_code"],
                        line["gl_account"],
                        line["amount"],
                        p["tax_amount"] if first else "",
                        p["shipping_amount"] if first else "",
                        p["discount_amount"] if first else "",
                        p["total_amount"] if first else "",
                        p["idempotency_key"],
                    )
                ]
            )
        included.append(inv.id)
    record_audit(
        db,
        ctx=ctx,
        action="accounting.csv_downloaded",
        entity_type="organization",
        entity_id=ctx.organization_id,
        after={"invoice_ids": [str(i) for i in included], "skipped": len(skipped)},
    )
    return buf.getvalue(), included, skipped
