"""Members, invitations, password resets and organization creation (CLAUDE.md §1.3, §4.1).

Safeguards:
* Nobody changes their own role or status (ask another administrator).
* Only an owner can grant, change or remove the owner role, or reset an owner's password.
* The last active owner cannot be demoted or disabled.
* Disabling a member revokes their sessions in that organization.
* Invite and reset links are single-use, expire, and are stored only as SHA-256 hashes. The
  plain link is returned once to the issuing admin (no real email provider in this build).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, available_timezones

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.permissions import Role
from app.core.tenancy import OrgContext
from app.modules.approvals import service as approvals
from app.modules.audit.models import ActorType
from app.modules.audit.service import record_audit
from app.modules.auth.models import AccountToken, UserSession
from app.modules.auth.rate_limit import login_throttle
from app.modules.auth.security import hash_password, hash_token, new_token, verify_password
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
    OrganizationStatus,
)
from app.modules.users.models import User, UserStatus

INVITE_TTL = timedelta(days=7)
RESET_TTL = timedelta(hours=24)
MIN_PASSWORD = 12


class MemberRuleError(AppError):
    status_code = 422
    code = "member_rule_violation"


class InvalidTokenError(AppError):
    status_code = 400
    code = "invalid_token"


def _now() -> datetime:
    return datetime.now(UTC)


def check_password(password: str, email: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise MemberRuleError(f"Passwords must be at least {MIN_PASSWORD} characters")
    if len(password) > 256:
        raise MemberRuleError("Passwords must be at most 256 characters")
    if password.strip().lower() == email.strip().lower():
        raise MemberRuleError("The password must not be the email address")


@dataclass(frozen=True)
class IssuedLink:
    url: str
    expires_at: datetime


def _issue(
    db: Session,
    *,
    purpose: str,
    user_id: uuid.UUID,
    organization_id: uuid.UUID | None,
    membership_id: uuid.UUID | None,
    created_by: uuid.UUID | None,
    ttl: timedelta,
) -> IssuedLink:
    # A new link replaces any unused link of the same purpose for the same user.
    db.execute(
        update(AccountToken)
        .where(
            AccountToken.user_id == user_id,
            AccountToken.purpose == purpose,
            AccountToken.used_at.is_(None),
            AccountToken.revoked_at.is_(None),
        )
        .values(revoked_at=_now())
    )
    token = new_token()
    expires = _now() + ttl
    db.add(
        AccountToken(
            purpose=purpose,
            token_hash=hash_token(token),
            user_id=user_id,
            organization_id=organization_id,
            membership_id=membership_id,
            created_by_user_id=created_by,
            expires_at=expires,
        )
    )
    path = "accept-invite" if purpose == "invite" else "reset-password"
    # Token in the URL fragment: never sent to servers or leaked in Referer headers.
    return IssuedLink(f"{get_settings().frontend_url.rstrip('/')}/{path}#token={token}", expires)


def _membership(db: Session, ctx: OrgContext, membership_id: uuid.UUID) -> OrganizationMembership:
    m = db.scalars(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == ctx.organization_id,
            OrganizationMembership.id == membership_id,
        )
        .with_for_update()
    ).one_or_none()
    if m is None:
        raise NotFoundError("Member not found")
    return m


def _active_owners(db: Session, organization_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count(OrganizationMembership.id)).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.role == Role.OWNER,
                OrganizationMembership.status == MembershipStatus.ACTIVE,
            )
        )
        or 0
    )


def invite(
    db: Session, ctx: OrgContext, *, email: str, full_name: str, role: Role
) -> tuple[OrganizationMembership, IssuedLink]:
    if role is Role.OWNER and ctx.role is not Role.OWNER:
        raise PermissionDeniedError("Only an owner can invite another owner")
    email = email.strip().lower()
    user = db.scalars(select(User).where(User.email == email)).one_or_none()  # citext
    if user is None:
        user = User(email=email, full_name=full_name.strip(), status=UserStatus.ACTIVE)
        db.add(user)
        db.flush()
    elif db.scalar(
        select(OrganizationMembership.id).where(
            OrganizationMembership.organization_id == ctx.organization_id,
            OrganizationMembership.user_id == user.id,
        )
    ):
        raise ConflictError("This person is already a member (change their role or status instead)")
    membership = OrganizationMembership(
        organization_id=ctx.organization_id,
        user_id=user.id,
        role=role,
        status=MembershipStatus.INVITED,
    )
    db.add(membership)
    db.flush()
    link = _issue(
        db,
        purpose="invite",
        user_id=user.id,
        organization_id=ctx.organization_id,
        membership_id=membership.id,
        created_by=ctx.user_id,
        ttl=INVITE_TTL,
    )
    record_audit(
        db,
        ctx=ctx,
        action="member.invited",
        entity_type="user",
        entity_id=user.id,
        after={"role": role, "membership_id": membership.id, "expires_at": link.expires_at},
    )
    return membership, link


def reissue_invite(db: Session, ctx: OrgContext, membership_id: uuid.UUID) -> IssuedLink:
    m = _membership(db, ctx, membership_id)
    if m.status is not MembershipStatus.INVITED:
        raise ConflictError("Only pending invitations can get a new link")
    if m.role is Role.OWNER and ctx.role is not Role.OWNER:
        raise PermissionDeniedError("Only an owner can manage another owner")
    link = _issue(
        db,
        purpose="invite",
        user_id=m.user_id,
        organization_id=m.organization_id,
        membership_id=m.id,
        created_by=ctx.user_id,
        ttl=INVITE_TTL,
    )
    record_audit(
        db,
        ctx=ctx,
        action="member.invite_reissued",
        entity_type="user",
        entity_id=m.user_id,
        after={"membership_id": m.id},
    )
    return link


def update_member(
    db: Session,
    ctx: OrgContext,
    membership_id: uuid.UUID,
    *,
    role: Role | None,
    status: MembershipStatus | None,
    reason: str | None,
) -> OrganizationMembership:
    m = _membership(db, ctx, membership_id)
    if m.user_id == ctx.user_id:
        raise MemberRuleError("You cannot change your own role or status")
    touches_owner = m.role is Role.OWNER or role is Role.OWNER
    if touches_owner and ctx.role is not Role.OWNER:
        raise PermissionDeniedError("Only an owner can grant, change or remove the owner role")
    if status is MembershipStatus.INVITED:
        raise MemberRuleError("Use a new invitation link instead")
    if m.status is MembershipStatus.INVITED and status is MembershipStatus.ACTIVE:
        raise MemberRuleError("An invited person becomes active by accepting the invitation")
    before: dict[str, Any] = {"role": m.role, "status": m.status}
    losing_owner = (
        m.role is Role.OWNER
        and m.status is MembershipStatus.ACTIVE
        and ((role is not None and role is not Role.OWNER) or status is MembershipStatus.DISABLED)
    )
    if losing_owner and _active_owners(db, m.organization_id) <= 1:
        raise MemberRuleError("The organization must keep at least one active owner")
    if role is not None:
        m.role = role
    if status is not None:
        m.status = status
    if m.status is MembershipStatus.DISABLED or role is not None:
        # Permissions are read per request, but end sessions so a change is immediate.
        db.execute(
            update(UserSession)
            .where(
                UserSession.user_id == m.user_id,
                UserSession.active_organization_id == m.organization_id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=_now())
        )
    if m.status is MembershipStatus.DISABLED:
        db.execute(
            update(AccountToken)
            .where(AccountToken.membership_id == m.id, AccountToken.used_at.is_(None))
            .values(revoked_at=_now())
        )
    after = {"role": m.role, "status": m.status}
    if after != before:
        record_audit(
            db,
            ctx=ctx,
            action="member.updated",
            entity_type="user",
            entity_id=m.user_id,
            before=before,
            after={**after, "membership_id": m.id},
            reason=reason,
        )
    return m


def password_reset_link(db: Session, ctx: OrgContext, membership_id: uuid.UUID) -> IssuedLink:
    m = _membership(db, ctx, membership_id)
    if m.user_id == ctx.user_id:
        raise MemberRuleError("Change your own password from your account page")
    if m.status is not MembershipStatus.ACTIVE:
        raise MemberRuleError("Only active members can be sent a password reset link")
    if m.role is Role.OWNER and ctx.role is not Role.OWNER:
        raise PermissionDeniedError("Only an owner can reset an owner's password")
    link = _issue(
        db,
        purpose="password_reset",
        user_id=m.user_id,
        organization_id=m.organization_id,
        membership_id=m.id,
        created_by=ctx.user_id,
        ttl=RESET_TTL,
    )
    record_audit(
        db,
        ctx=ctx,
        action="member.password_reset_issued",
        entity_type="user",
        entity_id=m.user_id,
        after={"membership_id": m.id, "expires_at": link.expires_at},
    )
    return link


def _redeem(db: Session, token: str, purpose: str) -> AccountToken:
    row = db.scalars(
        select(AccountToken)
        .where(AccountToken.token_hash == hash_token(token), AccountToken.purpose == purpose)
        .with_for_update()
    ).one_or_none()
    if row is None or row.used_at or row.revoked_at or row.expires_at <= _now():
        # One message for unknown, used, revoked and expired: nothing to probe.
        raise InvalidTokenError(
            "This link is invalid or has expired. Ask an administrator for a new one."
        )
    row.used_at = _now()
    return row


def accept_invite(
    db: Session, token: str, password: str | None, full_name: str | None
) -> tuple[User, uuid.UUID]:
    row = _redeem(db, token, "invite")
    user = db.get_one(User, row.user_id)
    m = db.get(OrganizationMembership, row.membership_id) if row.membership_id else None
    if m is None or m.status is not MembershipStatus.INVITED:
        raise InvalidTokenError(
            "This link is invalid or has expired. Ask an administrator for a new one."
        )
    if user.password_hash is None:
        if not password:
            raise MemberRuleError("Choose a password to finish setting up your account")
        check_password(password, user.email)
        user.password_hash = hash_password(password)
    elif password and not verify_password(user.password_hash, password):
        # Existing account: the link proves the email; a password is not required, but a
        # wrong one is never silently accepted or overwritten.
        raise MemberRuleError("That is not the password of your existing account")
    if full_name and full_name.strip():
        user.full_name = full_name.strip()
    user.status = UserStatus.ACTIVE
    m.status = MembershipStatus.ACTIVE
    record_audit(
        db,
        action="member.invite_accepted",
        entity_type="user",
        entity_id=user.id,
        organization_id=m.organization_id,
        actor_id=user.id,
        after={"membership_id": m.id, "role": m.role},
    )
    return user, m.organization_id


def reset_password(db: Session, token: str, password: str) -> User:
    row = _redeem(db, token, "password_reset")
    user = db.get_one(User, row.user_id)
    check_password(password, user.email)
    user.password_hash = hash_password(password)
    _revoke_all_sessions(db, user.id)
    login_throttle.reset(user.email)
    record_audit(
        db,
        action="auth.password_reset",
        entity_type="user",
        entity_id=user.id,
        organization_id=row.organization_id,
        actor_id=user.id,
    )
    return user


def change_password(
    db: Session, user: User, current_session_id: uuid.UUID, current: str, new: str
) -> None:
    if not verify_password(user.password_hash, current):
        raise MemberRuleError("The current password is not correct")
    check_password(new, user.email)
    user.password_hash = hash_password(new)
    _revoke_all_sessions(db, user.id, keep=current_session_id)
    record_audit(
        db,
        action="auth.password_changed",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        actor_type=ActorType.USER,
    )


def _revoke_all_sessions(db: Session, user_id: uuid.UUID, keep: uuid.UUID | None = None) -> None:
    stmt = (
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    if keep is not None:
        stmt = stmt.where(UserSession.id != keep)
    db.execute(stmt)


def valid_timezone(tz: str) -> str:
    if tz not in available_timezones():
        raise MemberRuleError(f"Unknown timezone '{tz}'")
    ZoneInfo(tz)
    return tz


def create_organization(
    db: Session, user: User, *, name: str, legal_name: str | None, timezone: str, currency: str
) -> Organization:
    org = Organization(
        name=name.strip(),
        legal_name=(legal_name or "").strip() or None,
        status=OrganizationStatus.ACTIVE,
        default_currency=currency,
        timezone=valid_timezone(timezone),
        settings_json={},
        is_demo=False,
    )
    db.add(org)
    db.flush()
    db.add(
        OrganizationMembership(
            organization_id=org.id,
            user_id=user.id,
            role=Role.OWNER,
            status=MembershipStatus.ACTIVE,
        )
    )
    approvals.ensure_default_policies(db, org.id)
    record_audit(
        db,
        action="organization.created",
        entity_type="organization",
        entity_id=org.id,
        organization_id=org.id,
        actor_id=user.id,
        after={"name": org.name, "timezone": org.timezone, "currency": currency},
    )
    return org
