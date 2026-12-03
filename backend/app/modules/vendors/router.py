from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import StringConstraints
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.crud import apply_changes, check_version, escape_like, flush_or_conflict
from app.core.database import get_db
from app.core.money import CurrencyField
from app.core.pagination import Page, PageParams, apply_sort, page_params, paginate
from app.core.permissions import Permission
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
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import require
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
    before, after = apply_changes(vendor, changes)
    if after:
        flush_or_conflict(db, f"Vendor code '{vendor.vendor_code}' already exists")
        action = "vendor.status_changed" if "status" in after else "vendor.updated"
        record_audit(
            db,
            ctx=ctx,
            action=action,
            entity_type="vendor",
            entity_id=vendor.id,
            before=before,
            after=after,
        )
    db.commit()
    db.refresh(vendor)
    return VendorOut.model_validate(vendor)
