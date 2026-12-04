from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import StringConstraints
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.crud import apply_changes, check_version, escape_like, flush_or_conflict
from app.core.database import get_db
from app.core.errors import PermissionDeniedError
from app.core.money import CurrencyField
from app.core.pagination import Page, PageParams, apply_sort, page_params, paginate
from app.core.permissions import Permission, Role
from app.core.schemas import (
    Code,
    LongText,
    Name,
    PatchModel,
    RequestModel,
    ResponseModel,
    ShortText,
    reject_nulls,
)
from app.core.tenancy import OrgContext, TenantRepository
from app.modules.audit.models import AuditLog
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import require
from app.modules.invoices.models import Invoice
from app.modules.notifications import service as notifications
from app.modules.organizations.models import MembershipStatus, OrganizationMembership
from app.modules.purchase_orders.models import PurchaseOrder
from app.modules.vendors.models import Vendor, VendorStatus

router = APIRouter(prefix="/vendors", tags=["vendors"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.VENDORS_READ))]
CanManage = Annotated[OrgContext, Depends(require(Permission.VENDORS_MANAGE))]

Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)]
Terms = Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)]
LegalName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class VendorRepository(TenantRepository[Vendor]):
    model = Vendor
    entity_label = "Vendor"


class VendorCreate(RequestModel):
    vendor_code: Code
    legal_name: LegalName
    display_name: Name
    status: VendorStatus = VendorStatus.PENDING
    contact_name: ShortText | None = None
    contact_email: Email | None = None
    contact_phone: Phone | None = None
    remit_to_address: LongText | None = None
    payment_terms: Terms | None = None
    default_currency: CurrencyField = "USD"
    approved_vendor: bool = False
    external_accounting_id: ShortText | None = None


class VendorUpdate(PatchModel):
    vendor_code: Code | None = None
    legal_name: LegalName | None = None
    display_name: Name | None = None
    status: VendorStatus | None = None
    contact_name: ShortText | None = None
    contact_email: Email | None = None
    contact_phone: Phone | None = None
    remit_to_address: LongText | None = None
    payment_terms: Terms | None = None
    default_currency: CurrencyField | None = None
    approved_vendor: bool | None = None
    external_accounting_id: ShortText | None = None


class VendorOut(ResponseModel):
    id: uuid.UUID
    vendor_code: str
    legal_name: str
    display_name: str
    status: VendorStatus
    contact_name: str | None
    contact_email: str | None
    contact_phone: str | None
    remit_to_address: str | None
    payment_terms: str | None
    default_currency: str
    approved_vendor: bool
    external_accounting_id: str | None
    version: int
    created_at: datetime
    updated_at: datetime


_AUDITED = (
    "vendor_code",
    "legal_name",
    "display_name",
    "status",
    "contact_name",
    "contact_email",
    "contact_phone",
    "remit_to_address",
    "payment_terms",
    "default_currency",
    "approved_vendor",
    "external_accounting_id",
)


def _snapshot(v: Vendor) -> dict[str, Any]:
    return {f: getattr(v, f) for f in _AUDITED}


# Payment-instruction and accounting-mapping fields (TRIAGE decision 7, SEC-05,
# CLAUDE.md §5.7/§9.4): only owners and finance controllers may set or change them;
# every change is audited with before/after and announced to the other owners/finance.
PAYMENT_DETAIL_FIELDS = ("remit_to_address", "external_accounting_id")
PAYMENT_DETAIL_ROLES = frozenset({Role.OWNER, Role.FINANCE_CONTROLLER})


def _ensure_may_change_payment_details(ctx: OrgContext, fields: set[str]) -> None:
    touched = sorted(fields & set(PAYMENT_DETAIL_FIELDS))
    if touched and ctx.role not in PAYMENT_DETAIL_ROLES:
        raise PermissionDeniedError(
            f"Only an owner or finance controller can set {', '.join(touched)}"
        )


def _announce_payment_detail_change(
    db: Session, ctx: OrgContext, vendor: Vendor, changed: list[str]
) -> None:
    recipients = db.scalars(
        select(OrganizationMembership.user_id).where(
            OrganizationMembership.organization_id == ctx.organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
            OrganizationMembership.role.in_(PAYMENT_DETAIL_ROLES),
            OrganizationMembership.user_id != ctx.user_id,
        )
    )
    notifications.notify(
        db,
        organization_id=ctx.organization_id,
        user_ids=list(recipients),
        kind="vendor_payment_details_changed",
        title=f"Payment details changed for vendor {vendor.display_name}",
        body=(
            f"{', '.join(changed)} changed. Verify the change independently with the vendor "
            "(using contact details already on file) before approving payments."
        ),
        dedupe_key=f"vendor-payment:{vendor.id}:{vendor.version}",
        entity_type="vendor",
        entity_id=vendor.id,
        link=f"/vendors/{vendor.id}",
    )


@router.get("", response_model=Page[VendorOut])
def list_vendors(
    ctx: CanRead,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Query(max_length=100)] = None,
    vendor_status: Annotated[VendorStatus | None, Query(alias="status")] = None,
    approved: bool | None = None,
) -> Page[VendorOut]:
    stmt = VendorRepository(db, ctx).scoped_select()
    if q:
        term = f"%{escape_like(q)}%"
        stmt = stmt.where(
            or_(
                Vendor.vendor_code.ilike(term),
                Vendor.display_name.ilike(term),
                Vendor.legal_name.ilike(term),
            )
        )
    if vendor_status:
        stmt = stmt.where(Vendor.status == vendor_status)
    if approved is not None:
        stmt = stmt.where(Vendor.approved_vendor.is_(approved))
    stmt = apply_sort(
        stmt,
        params.sort,
        {
            "vendor_code": Vendor.vendor_code,
            "display_name": Vendor.display_name,
            "status": Vendor.status,
            "created_at": Vendor.created_at,
        },
        [Vendor.display_name, Vendor.id],
    )
    items, total = paginate(db, stmt, params)
    return Page(
        items=[VendorOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.post("", response_model=VendorOut, status_code=status.HTTP_201_CREATED)
def create_vendor(body: VendorCreate, ctx: CanManage, db: DbSession) -> VendorOut:
    _ensure_may_change_payment_details(
        ctx, {f for f in PAYMENT_DETAIL_FIELDS if getattr(body, f) is not None}
    )
    vendor = VendorRepository(db, ctx).add(Vendor(**body.model_dump()))
    flush_or_conflict(db, f"Vendor code '{body.vendor_code}' already exists")
    record_audit(
        db,
        ctx=ctx,
        action="vendor.created",
        entity_type="vendor",
        entity_id=vendor.id,
        after=_snapshot(vendor),
    )
    db.commit()
    return VendorOut.model_validate(vendor)


@router.get("/{vendor_id}", response_model=VendorOut)
def get_vendor(vendor_id: uuid.UUID, ctx: CanRead, db: DbSession) -> VendorOut:
    return VendorOut.model_validate(VendorRepository(db, ctx).get(vendor_id))


@router.patch("/{vendor_id}", response_model=VendorOut)
def update_vendor(
    vendor_id: uuid.UUID, body: VendorUpdate, ctx: CanManage, db: DbSession
) -> VendorOut:
    vendor = VendorRepository(db, ctx).get(vendor_id, for_update=True)
    check_version(vendor.version, body.version)
    changes = body.changes()
    reject_nulls(
        changes,
        [
            "vendor_code",
            "legal_name",
            "display_name",
            "status",
            "default_currency",
            "approved_vendor",
        ],
    )
    _ensure_may_change_payment_details(
        ctx,
        {f for f in PAYMENT_DETAIL_FIELDS if f in changes and changes[f] != getattr(vendor, f)},
    )
    before, after = apply_changes(vendor, changes)
    if after:
        flush_or_conflict(db, f"Vendor code '{vendor.vendor_code}' already exists")
        payment = [f for f in PAYMENT_DETAIL_FIELDS if f in after]
        other = [f for f in after if f not in PAYMENT_DETAIL_FIELDS]
        if other:
            action = "vendor.status_changed" if "status" in after else "vendor.updated"
            record_audit(
                db,
                ctx=ctx,
                action=action,
                entity_type="vendor",
                entity_id=vendor.id,
                before={f: before[f] for f in other},
                after={f: after[f] for f in other},
            )
        if payment:
            record_audit(
                db,
                ctx=ctx,
                action="vendor.payment_details_changed",
                entity_type="vendor",
                entity_id=vendor.id,
                before={f: before[f] for f in payment},
                after={f: after[f] for f in payment},
            )
            _announce_payment_detail_change(db, ctx, vendor, payment)
    db.commit()
    db.refresh(vendor)
    return VendorOut.model_validate(vendor)


class ActivityPO(ResponseModel):
    id: uuid.UUID
    po_number: str
    status: str
    order_date: date
    total_amount: Decimal | None


class ActivityInvoice(ResponseModel):
    id: uuid.UUID
    invoice_number: str
    status: str
    invoice_date: date | None
    total_amount: Decimal | None


class ActivityEvent(ResponseModel):
    action: str
    actor_id: uuid.UUID | None
    created_at: datetime


class VendorActivityOut(ResponseModel):
    vendor_id: uuid.UUID
    purchase_orders: list[ActivityPO]
    invoices: list[ActivityInvoice] | None  # None: caller cannot read invoices
    events: list[ActivityEvent]


@router.get("/{vendor_id}/activity", response_model=VendorActivityOut)
def vendor_activity(
    vendor_id: uuid.UUID,
    ctx: CanRead,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> VendorActivityOut:
    """Recent purchase orders, invoices and audited vendor changes (CLAUDE.md §7)."""
    vendor = VendorRepository(db, ctx).get(vendor_id)
    po_stmt = select(PurchaseOrder).where(
        PurchaseOrder.organization_id == ctx.organization_id,
        PurchaseOrder.vendor_id == vendor.id,
    )
    if ctx.is_project_scoped:
        po_stmt = po_stmt.where(PurchaseOrder.project_id.in_(ctx.project_ids))
    pos = db.scalars(po_stmt.order_by(PurchaseOrder.created_at.desc()).limit(limit))
    invoices = None
    if ctx.can(Permission.INVOICES_READ):
        inv_stmt = select(Invoice).where(
            Invoice.organization_id == ctx.organization_id, Invoice.vendor_id == vendor.id
        )
        if ctx.is_project_scoped:
            inv_stmt = inv_stmt.where(Invoice.project_id.in_(ctx.project_ids))
        invoices = [
            ActivityInvoice(
                id=i.id,
                invoice_number=i.invoice_number,
                status=i.status.value,
                invoice_date=i.invoice_date,
                total_amount=i.total_amount,
            )
            for i in db.scalars(inv_stmt.order_by(Invoice.created_at.desc()).limit(limit))
        ]
    events = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.organization_id == ctx.organization_id,
            AuditLog.entity_type == "vendor",
            AuditLog.entity_id == vendor.id,
        )
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    prices = ctx.can(Permission.INVOICES_READ)
    return VendorActivityOut(
        vendor_id=vendor.id,
        purchase_orders=[
            ActivityPO(
                id=p.id,
                po_number=p.po_number,
                status=p.status.value,
                order_date=p.order_date,
                total_amount=p.total_amount if prices else None,
            )
            for p in pos
        ],
        invoices=invoices,
        events=[
            ActivityEvent(action=e.action, actor_id=e.actor_id, created_at=e.created_at)
            for e in events
        ],
    )
