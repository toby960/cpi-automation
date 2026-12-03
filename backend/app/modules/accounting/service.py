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
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crud import check_version
from app.core.csvutil import csv_safe
from app.core.errors import AppError, ConflictError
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
from app.modules.audit.models import ActorType
from app.modules.audit.service import record_audit
from app.modules.cost_codes.models import CostCode
from app.modules.invoices import service as invoices
from app.modules.invoices.models import Invoice, InvoiceLine, InvoiceStatus
from app.modules.notifications import service as notifications
from app.modules.projects.models import Project
from app.modules.purchase_orders.models import PurchaseOrder, PurchaseOrderLine
from app.modules.vendors.models import Vendor, VendorStatus
from app.workers import queue
from app.workers.models import Job, JobStatus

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


@dataclass
class Preview:
    payload: dict[str, Any]
    issues: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues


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
    return Preview(payload, issues)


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


def prepare(db: Session, ctx: OrgContext, inv: Invoice, version: int) -> Preview:
    check_version(inv.version, version)
    if inv.status is not InvoiceStatus.APPROVED:
        raise ExportRuleError(
            f"Only approved invoices can be prepared for export (this one is {inv.status.value})"
        )
    preview = build_preview(db, inv)
    if not preview.ok:
        raise MappingIncompleteError("Fix these before export", details={"issues": preview.issues})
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
    if not preview.ok:
        raise MappingIncompleteError("Fix these before export", details={"issues": preview.issues})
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
        if event.status is SyncStatus.FAILED:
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

CSV_COLUMNS = [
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
            skipped.append(f"{inv.invoice_number}: {preview.issues[0]}")
            continue
        p = preview.payload
        for line in p["lines"]:
            writer.writerow(
                [
                    csv_safe(v)
                    for v in (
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
                        p["tax_amount"],
                        p["shipping_amount"],
                        p["discount_amount"],
                        p["total_amount"],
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
