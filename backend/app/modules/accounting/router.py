from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import NotFoundError
from app.core.money import AmountField
from app.core.pagination import Page, PageParams, page_params, paginate
from app.core.permissions import Permission
from app.core.schemas import RequestModel, ResponseModel
from app.core.tenancy import OrgContext
from app.modules.accounting import service
from app.modules.accounting.models import (
    ACTIVE_SYNC_STATUSES,
    IntegrationSyncEvent,
    SyncStatus,
)
from app.modules.accounting.providers import CAPABILITIES, MockAccountingProvider
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import require
from app.modules.cost_codes.models import CostCode
from app.modules.invoices import service as invoices
from app.modules.invoices.models import Invoice, InvoiceStatus
from app.modules.vendors.models import Vendor, VendorStatus

router = APIRouter(tags=["accounting"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.ACCOUNTING_READ))]
CanExport = Annotated[OrgContext, Depends(require(Permission.ACCOUNTING_EXPORT))]
CanMap = Annotated[OrgContext, Depends(require(Permission.ACCOUNTING_MAPPINGS_MANAGE))]
ExternalRef = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._:/-]+$"
    ),
]
# References typed back from an accounting system may contain spaces, '#' or accented
# letters (ACC-03). Control characters and a leading spreadsheet-formula character
# (= + - @) are refused.
BillReference = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=100,
        pattern=r"^[^\x00-\x1f\x7f=+\-@][^\x00-\x1f\x7f]*$",
    ),
]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


# --- Schemas ----------------------------------------------------------------------------------


class SyncEventOut(ResponseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str | None = None
    vendor_name: str | None = None
    total_amount: AmountField | None = None
    provider: str
    status: SyncStatus
    attempt_count: int
    external_id: str | None
    reconciled: bool
    last_error_safe: str | None
    in_progress: bool
    retryable: bool
    abandonable: bool = False
    created_at: datetime
    confirmed_at: datetime | None


class ExportPreviewOut(ResponseModel):
    invoice_id: uuid.UUID
    invoice_status: InvoiceStatus
    provider: str
    payload: dict[str, Any]
    issues: list[str]
    mapping_changed: bool = False
    can_prepare: bool
    can_confirm_mapping: bool = False
    can_export: bool
    can_manual_confirm: bool
    event: SyncEventOut | None


class VersionIn(RequestModel):
    version: int


class PrepareIn(RequestModel):
    version: int
    # Re-confirm accounting-mapping changes made after approval (ACC-01); must be a different
    # user from whoever changed the mapping.
    confirm_mapping_changes: bool = False


class AbandonIn(RequestModel):
    reason: Reason


class ManualConfirmIn(RequestModel):
    version: int
    external_reference: BillReference


class VendorMappingOut(ResponseModel):
    id: uuid.UUID
    vendor_code: str
    display_name: str
    status: VendorStatus
    external_accounting_id: str | None


class CostCodeMappingOut(ResponseModel):
    id: uuid.UUID
    code: str
    name: str
    active: bool
    gl_account: str | None


class MappingsOut(ResponseModel):
    vendors: list[VendorMappingOut]
    cost_codes: list[CostCodeMappingOut]
    unmapped_vendors: int
    unmapped_cost_codes: int


class VendorMappingIn(RequestModel):
    external_accounting_id: ExternalRef | None


class CostCodeMappingIn(RequestModel):
    gl_account: ExternalRef | None


class ConnectionOut(ResponseModel):
    provider: str
    status: str
    last_sync_at: datetime | None
    last_error_safe: str | None
    push_bills: bool
    manual_confirmation: bool
    health_ok: bool
    health_detail: str
    is_mock: bool


class StatusOut(ResponseModel):
    connection: ConnectionOut
    ready_for_export: int
    approved_not_prepared: int
    events_by_status: dict[str, int]
    available_providers: list[str]


class ProviderIn(RequestModel):
    provider: Literal["mock", "csv"]


# --- Presenters -------------------------------------------------------------------------------


def _event_out(
    db: Session, ev: IntegrationSyncEvent, inv: Invoice | None = None, vendor: str | None = None
) -> SyncEventOut:
    in_progress = ev.status in ACTIVE_SYNC_STATUSES and service.job_active(db, ev)
    stuck = service.is_stuck(db, ev)
    return SyncEventOut(
        id=ev.id,
        invoice_id=ev.entity_id,
        invoice_number=inv.invoice_number if inv else None,
        vendor_name=vendor,
        total_amount=inv.total_amount if inv else None,
        provider=ev.provider,
        status=ev.status,
        attempt_count=ev.attempt_count,
        external_id=ev.external_id,
        reconciled=ev.reconciled,
        last_error_safe=ev.last_error_safe,
        in_progress=in_progress,
        retryable=(ev.status in (SyncStatus.FAILED, SyncStatus.UNKNOWN) or stuck)
        and not in_progress,
        abandonable=(ev.status is SyncStatus.UNKNOWN or stuck) and not in_progress,
        created_at=ev.created_at,
        confirmed_at=ev.confirmed_at,
    )


def _preview(db: Session, ctx: OrgContext, inv: Invoice) -> ExportPreviewOut:
    conn = service.connection(db, ctx.organization_id)
    caps = CAPABILITIES[conn.provider]
    preview = service.build_preview(db, inv)
    ev = service.latest_event(db, inv)
    ev_out = _event_out(db, ev, inv) if ev else None
    ready = inv.status is InvoiceStatus.READY_FOR_EXPORT
    exportable = ev_out is None or ev_out.retryable or ev_out.status is SyncStatus.PENDING
    return ExportPreviewOut(
        invoice_id=inv.id,
        invoice_status=inv.status,
        provider=conn.provider,
        payload=preview.payload,
        issues=preview.all_issues,
        mapping_changed=bool(preview.mapping_changes),
        can_prepare=inv.status is InvoiceStatus.APPROVED and preview.ok,
        can_confirm_mapping=bool(preview.mapping_changes)
        and not preview.issues
        and inv.status in (InvoiceStatus.APPROVED, InvoiceStatus.READY_FOR_EXPORT)
        and all(c.changed_by != ctx.user_id for c in preview.mapping_changes),
        can_export=ready
        and caps.push_bills
        and preview.ok
        and exportable
        and not (ev_out and ev_out.in_progress),
        can_manual_confirm=ready and caps.manual_confirmation and preview.ok,
        event=ev_out,
    )


# --- Invoice export endpoints -----------------------------------------------------------------


@router.get("/invoices/{invoice_id}/export-preview", response_model=ExportPreviewOut)
def export_preview(invoice_id: uuid.UUID, ctx: CanRead, db: DbSession) -> ExportPreviewOut:
    inv = invoices.load_invoice(db, ctx, invoice_id)
    out = _preview(db, ctx, inv)
    db.commit()  # the connection row may have been created on first use
    return out


@router.post("/invoices/{invoice_id}/prepare-export", response_model=ExportPreviewOut)
def prepare_export(
    invoice_id: uuid.UUID, body: PrepareIn, ctx: CanExport, db: DbSession
) -> ExportPreviewOut:
    inv = invoices.load_invoice(db, ctx, invoice_id, for_update=True)
    service.prepare(
        db, ctx, inv, body.version, confirm_mapping_changes=body.confirm_mapping_changes
    )
    db.flush()
    out = _preview(db, ctx, inv)
    db.commit()
    return out


@router.post("/invoices/{invoice_id}/export", response_model=ExportPreviewOut, status_code=202)
def export_invoice(invoice_id: uuid.UUID, ctx: CanExport, db: DbSession) -> ExportPreviewOut:
    """Queue the push to the accounting provider. Safe to call repeatedly: one invoice
    has one sync event and one idempotency key, so it can never become two bills."""
    inv = invoices.load_invoice(db, ctx, invoice_id, for_update=True)
    service.request_export(db, ctx, inv)
    db.flush()
    out = _preview(db, ctx, inv)
    db.commit()
    return out


@router.post("/invoices/{invoice_id}/export/abandon", response_model=ExportPreviewOut)
def abandon_export(
    invoice_id: uuid.UUID, body: AbandonIn, ctx: CanMap, db: DbSession
) -> ExportPreviewOut:
    """Owner/finance: give up on an export whose outcome is unknown or that is stuck, so it
    can be retried, switched to CSV or confirmed by hand. Audited (ACC-04)."""
    inv = invoices.load_invoice(db, ctx, invoice_id, for_update=True)
    service.abandon(db, ctx, inv, body.reason)
    db.flush()
    out = _preview(db, ctx, inv)
    db.commit()
    return out


@router.post("/invoices/{invoice_id}/export/manual-confirm", response_model=ExportPreviewOut)
def manual_confirm(
    invoice_id: uuid.UUID, body: ManualConfirmIn, ctx: CanExport, db: DbSession
) -> ExportPreviewOut:
    inv = invoices.load_invoice(db, ctx, invoice_id, for_update=True)
    service.manual_confirm(db, ctx, inv, body.version, body.external_reference)
    db.flush()
    out = _preview(db, ctx, inv)
    db.commit()
    return out


# --- Accounting workspace ---------------------------------------------------------------------


@router.get("/accounting/status", response_model=StatusOut)
def accounting_status(ctx: CanRead, db: DbSession) -> StatusOut:
    conn = service.connection(db, ctx.organization_id)
    caps = CAPABILITIES[conn.provider]
    health = MockAccountingProvider.health() if conn.provider == "mock" else None
    counts = dict(
        db.execute(
            select(IntegrationSyncEvent.status, func.count())
            .where(IntegrationSyncEvent.organization_id == ctx.organization_id)
            .group_by(IntegrationSyncEvent.status)
        ).all()
    )

    def invoices_in(status: InvoiceStatus) -> int:
        return (
            db.scalar(
                select(func.count(Invoice.id)).where(
                    Invoice.organization_id == ctx.organization_id, Invoice.status == status
                )
            )
            or 0
        )

    out = StatusOut(
        connection=ConnectionOut(
            provider=conn.provider,
            status=conn.status.value,
            last_sync_at=conn.last_sync_at,
            last_error_safe=conn.last_error_safe,
            push_bills=caps.push_bills,
            manual_confirmation=caps.manual_confirmation,
            health_ok=health.ok if health else True,
            health_detail=health.detail
            if health
            else "CSV mode: download, import by hand, then record each reference.",
            is_mock=conn.provider == "mock",
        ),
        ready_for_export=invoices_in(InvoiceStatus.READY_FOR_EXPORT),
        approved_not_prepared=invoices_in(InvoiceStatus.APPROVED),
        events_by_status={s.value: counts.get(s, 0) for s in SyncStatus},
        available_providers=list(CAPABILITIES),
    )
    db.commit()
    return out


@router.put("/accounting/connection", response_model=StatusOut)
def set_connection(body: ProviderIn, ctx: CanMap, db: DbSession) -> StatusOut:
    service.set_provider(db, ctx, body.provider)
    db.commit()
    return accounting_status(ctx, db)


@router.get("/accounting/exports", response_model=Page[SyncEventOut])
def list_exports(
    ctx: CanRead,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    status: Annotated[SyncStatus | None, Query()] = None,
) -> Page[SyncEventOut]:
    stmt = (
        select(IntegrationSyncEvent)
        .where(
            IntegrationSyncEvent.organization_id == ctx.organization_id,
            IntegrationSyncEvent.entity_type == "invoice",
        )
        .order_by(IntegrationSyncEvent.created_at.desc(), IntegrationSyncEvent.id)
    )
    if status is not None:
        stmt = stmt.where(IntegrationSyncEvent.status == status)
    events, total = paginate(db, stmt, params)
    invs = {
        i.id: i
        for i in db.scalars(
            select(Invoice).where(
                Invoice.organization_id == ctx.organization_id,
                Invoice.id.in_([e.entity_id for e in events]),
            )
        )
    }
    names = dict(
        db.execute(
            select(Vendor.id, Vendor.display_name).where(
                Vendor.organization_id == ctx.organization_id,
                Vendor.id.in_([i.vendor_id for i in invs.values() if i.vendor_id]),
            )
        ).all()
    )
    items = []
    for ev in events:
        inv = invs.get(ev.entity_id)
        vendor = names.get(inv.vendor_id) if inv and inv.vendor_id else None
        items.append(_event_out(db, ev, inv, vendor))
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


@router.get(
    "/accounting/exports.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def download_csv(ctx: CanExport, db: DbSession) -> Response:
    """Bills for every invoice ready for export. Downloading does NOT mark anything
    exported: the AP specialist records each reference after importing."""
    text, included, skipped = service.build_csv(db, ctx)
    db.commit()
    return Response(
        content=text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="bills-ready-for-export.csv"',
            "X-Included-Invoices": str(len(included)),
            "X-Skipped-Invoices": str(len(skipped)),
            "Cache-Control": "no-store",
        },
    )


@router.get("/accounting/mappings", response_model=MappingsOut)
def get_mappings(ctx: CanRead, db: DbSession) -> MappingsOut:
    vendors = [
        VendorMappingOut(
            id=v.id,
            vendor_code=v.vendor_code,
            display_name=v.display_name,
            status=v.status,
            external_accounting_id=v.external_accounting_id,
        )
        for v in db.scalars(
            select(Vendor)
            .where(
                Vendor.organization_id == ctx.organization_id,
                Vendor.status != VendorStatus.ARCHIVED,
            )
            .order_by(Vendor.vendor_code)
        )
    ]
    codes = [
        CostCodeMappingOut(
            id=c.id, code=c.code, name=c.name, active=c.active, gl_account=service.gl_account(c)
        )
        for c in db.scalars(
            select(CostCode)
            .where(CostCode.organization_id == ctx.organization_id)
            .order_by(CostCode.code)
        )
    ]
    return MappingsOut(
        vendors=vendors,
        cost_codes=codes,
        unmapped_vendors=sum(
            1 for v in vendors if v.status is VendorStatus.ACTIVE and not v.external_accounting_id
        ),
        unmapped_cost_codes=sum(1 for c in codes if c.active and not c.gl_account),
    )


@router.put("/accounting/mappings/vendors/{vendor_id}", response_model=VendorMappingOut)
def map_vendor(
    vendor_id: uuid.UUID, body: VendorMappingIn, ctx: CanMap, db: DbSession
) -> VendorMappingOut:
    v = db.scalars(
        select(Vendor)
        .where(Vendor.organization_id == ctx.organization_id, Vendor.id == vendor_id)
        .with_for_update()
    ).one_or_none()
    if v is None:
        raise NotFoundError("Vendor not found")
    before = v.external_accounting_id
    if before != body.external_accounting_id:
        v.external_accounting_id = body.external_accounting_id
        record_audit(
            db,
            ctx=ctx,
            action="accounting.vendor_mapped",
            entity_type="vendor",
            entity_id=v.id,
            before={"external_accounting_id": before},
            after={"external_accounting_id": v.external_accounting_id},
        )
    db.commit()
    return VendorMappingOut(
        id=v.id,
        vendor_code=v.vendor_code,
        display_name=v.display_name,
        status=v.status,
        external_accounting_id=v.external_accounting_id,
    )


@router.put("/accounting/mappings/cost-codes/{cost_code_id}", response_model=CostCodeMappingOut)
def map_cost_code(
    cost_code_id: uuid.UUID, body: CostCodeMappingIn, ctx: CanMap, db: DbSession
) -> CostCodeMappingOut:
    c = db.scalars(
        select(CostCode)
        .where(CostCode.organization_id == ctx.organization_id, CostCode.id == cost_code_id)
        .with_for_update()
    ).one_or_none()
    if c is None:
        raise NotFoundError("Cost code not found")
    before = service.gl_account(c)
    if before != body.gl_account:
        mapping = dict(c.external_mapping_json or {})
        if body.gl_account is None:
            mapping.pop(service.GL_KEY, None)
        else:
            mapping[service.GL_KEY] = body.gl_account
        c.external_mapping_json = mapping
        record_audit(
            db,
            ctx=ctx,
            action="accounting.cost_code_mapped",
            entity_type="cost_code",
            entity_id=c.id,
            before={"gl_account": before},
            after={"gl_account": body.gl_account},
        )
    db.commit()
    return CostCodeMappingOut(
        id=c.id, code=c.code, name=c.name, active=c.active, gl_account=service.gl_account(c)
    )
