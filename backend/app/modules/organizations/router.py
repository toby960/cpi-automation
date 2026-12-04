from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.pagination import Page, PageParams, apply_sort, page_params, paginate
from app.core.permissions import Permission, Role
from app.core.schemas import RequestModel, ResponseModel
from app.core.tenancy import OrgContext
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import require
from app.modules.organizations import members
from app.modules.organizations import settings as org_settings
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
)
from app.modules.users.models import User

router = APIRouter(prefix="/organizations/current", tags=["organizations"])

DbSession = Annotated[Session, Depends(get_db)]


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    legal_name: str | None
    status: str
    default_currency: str
    timezone: str
    is_demo: bool


class MemberOut(BaseModel):
    membership_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    role: Role
    status: MembershipStatus


@router.get("", response_model=OrganizationOut)
def current_organization(
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_READ))], db: DbSession
) -> OrganizationOut:
    org = db.get_one(Organization, ctx.organization_id)
    return OrganizationOut(
        id=org.id,
        name=org.name,
        legal_name=org.legal_name,
        status=org.status,
        default_currency=org.default_currency,
        timezone=org.timezone,
        is_demo=org.is_demo,
    )


@router.get("/members", response_model=Page[MemberOut])
def list_members(
    ctx: Annotated[OrgContext, Depends(require(Permission.MEMBERS_READ))],
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
) -> Page[MemberOut]:
    stmt = (
        select(OrganizationMembership)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(OrganizationMembership.organization_id == ctx.organization_id)
    )
    stmt = apply_sort(
        stmt,
        params.sort,
        allowed={
            "full_name": User.full_name,
            "email": User.email,
            "role": OrganizationMembership.role,
        },
        default=[User.full_name, OrganizationMembership.id],
    )
    memberships, total = paginate(db, stmt, params)
    users = {
        u.id: u
        for u in db.scalars(select(User).where(User.id.in_([m.user_id for m in memberships])))
    }
    items = [
        MemberOut(
            membership_id=m.id,
            user_id=m.user_id,
            email=users[m.user_id].email,
            full_name=users[m.user_id].full_name,
            role=m.role,
            status=m.status,
        )
        for m in memberships
    ]
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


# --- Member management (members:manage) ---------------------------------------------------------

CanManageMembers = Annotated[OrgContext, Depends(require(Permission.MEMBERS_MANAGE))]
CanManageOrg = Annotated[OrgContext, Depends(require(Permission.ORG_MANAGE))]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class InviteIn(RequestModel):
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
        ),
    ]
    full_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)
    ]
    role: Role


class LinkOut(ResponseModel):
    membership_id: uuid.UUID
    link: str
    expires_at: datetime
    note: str


class MemberUpdateIn(RequestModel):
    role: Role | None = None
    status: Literal["active", "disabled"] | None = None
    reason: Reason | None = None


LINK_NOTE = (
    "Copy this link and send it to the person yourself. It works once and is shown only now; "
    "this installation does not send email."
)


def _member_out(db: Session, m: OrganizationMembership) -> MemberOut:
    u = db.get_one(User, m.user_id)
    return MemberOut(
        membership_id=m.id,
        user_id=m.user_id,
        email=u.email,
        full_name=u.full_name,
        role=m.role,
        status=m.status,
    )


@router.post("/members", response_model=LinkOut, status_code=201)
def invite_member(body: InviteIn, ctx: CanManageMembers, db: DbSession) -> LinkOut:
    m, link = members.invite(db, ctx, email=body.email, full_name=body.full_name, role=body.role)
    db.commit()
    return LinkOut(membership_id=m.id, link=link.url, expires_at=link.expires_at, note=LINK_NOTE)


@router.patch("/members/{membership_id}", response_model=MemberOut)
def update_member(
    membership_id: uuid.UUID, body: MemberUpdateIn, ctx: CanManageMembers, db: DbSession
) -> MemberOut:
    m = members.update_member(
        db,
        ctx,
        membership_id,
        role=body.role,
        status=MembershipStatus(body.status) if body.status else None,
        reason=body.reason,
    )
    db.commit()
    return _member_out(db, m)


@router.post("/members/{membership_id}/invite-link", response_model=LinkOut)
def new_invite_link(membership_id: uuid.UUID, ctx: CanManageMembers, db: DbSession) -> LinkOut:
    link = members.reissue_invite(db, ctx, membership_id)
    db.commit()
    return LinkOut(
        membership_id=membership_id, link=link.url, expires_at=link.expires_at, note=LINK_NOTE
    )


@router.post("/members/{membership_id}/password-reset", response_model=LinkOut)
def password_reset_link(membership_id: uuid.UUID, ctx: CanManageMembers, db: DbSession) -> LinkOut:
    link = members.password_reset_link(db, ctx, membership_id)
    db.commit()
    return LinkOut(
        membership_id=membership_id, link=link.url, expires_at=link.expires_at, note=LINK_NOTE
    )


# --- Organization details and control settings (org:manage) -------------------------------------


class OrganizationUpdateIn(RequestModel):
    name: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
        | None
    ) = None
    legal_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = (
        None
    )
    timezone: Annotated[str, StringConstraints(max_length=64)] | None = None


@router.patch("", response_model=OrganizationOut)
def update_organization(
    body: OrganizationUpdateIn, ctx: CanManageOrg, db: DbSession
) -> OrganizationOut:
    org = db.scalars(
        select(Organization).where(Organization.id == ctx.organization_id).with_for_update()
    ).one()
    changes = body.model_dump(exclude_unset=True)
    if "timezone" in changes:
        members.valid_timezone(changes["timezone"])  # empty or unknown -> 422 invalid_timezone
    before = {k: getattr(org, k) for k in changes}
    for k, v in changes.items():
        if k == "legal_name":
            org.legal_name = v or None
        elif v is not None:
            setattr(org, k, v)
    after = {k: getattr(org, k) for k in changes}
    if before != after:
        record_audit(
            db,
            ctx=ctx,
            action="organization.updated",
            entity_type="organization",
            entity_id=org.id,
            before=before,
            after=after,
        )
    db.commit()
    return current_organization(ctx, db)


class MatchingSettings(RequestModel):
    price_tolerance_pct: Annotated[Decimal, Field(ge=0, le=50)]
    price_tolerance_amount: Annotated[Decimal, Field(ge=0, le=100000)]
    quantity_tolerance_pct: Annotated[Decimal, Field(ge=0, le=50)]
    rounding_tolerance: Annotated[Decimal, Field(ge=0, le=10)]


class ReceivingSettings(RequestModel):
    over_receipt_tolerance_pct: Annotated[Decimal, Field(ge=0, le=50)]


class ExtractionSettings(RequestModel):
    critical_threshold: Annotated[Decimal, Field(ge=Decimal("0.5"), le=1)]
    rounding_tolerance: Annotated[Decimal, Field(ge=0, le=10)]


class ControlSettings(RequestModel):
    matching: MatchingSettings
    receiving: ReceivingSettings
    extraction: ExtractionSettings


class ControlSettingsIn(ControlSettings):
    reason: Reason


class ControlSettingsOut(ResponseModel):
    settings: ControlSettings
    defaults: ControlSettings
    matching_policy_version: str


@router.get("/settings", response_model=ControlSettingsOut)
def get_settings_view(
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_READ))], db: DbSession
) -> ControlSettingsOut:
    org = db.get_one(Organization, ctx.organization_id)
    return ControlSettingsOut(
        settings=ControlSettings(**org_settings.effective(org)),
        defaults=ControlSettings(**org_settings.DEFAULTS),
        matching_policy_version=org_settings.matching_version(org),
    )


@router.put("/settings", response_model=ControlSettingsOut)
def put_settings(body: ControlSettingsIn, ctx: CanManageOrg, db: DbSession) -> ControlSettingsOut:
    org = db.scalars(
        select(Organization).where(Organization.id == ctx.organization_id).with_for_update()
    ).one()
    org_settings.update(db, ctx, org, body.model_dump(exclude={"reason"}), body.reason)
    db.commit()
    return get_settings_view(ctx, db)
