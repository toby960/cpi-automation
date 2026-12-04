"""Members, invitations, password resets and organization creation (CLAUDE.md §1.3, §4.1).

Safeguards:
* Nobody changes their own role or status (ask another administrator).
* Only an owner can grant, change or remove a role with approval authority (owner, finance
  controller, procurement manager, project manager) or manage a member who holds one; admins
  manage admin, AP specialist, site supervisor and auditor (D-67, QA SEC-03).
* Every role grant notifies the organization's other owners in-app.
* The last active owner cannot be demoted or disabled; concurrent changes are serialized by
  locking the organization's owner memberships (QA SEC-07).
* Disabling a member revokes their sessions in that organization.
* Invite and reset links are single-use, expire, and are stored only as SHA-256 hashes. The
  plain link is returned once to the issuer (no real email provider in this build).
* An invitation for an email that already has an account is accepted only with that account's
  current password (QA SEC-01). Password reset links are issued only by owners and only for
  people whose sole active membership is this organization, because the credential is global
  (D-68, QA SEC-02).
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
from app.core.permissions import APPROVAL_AUTHORITY_ROLES, Role
from app.core.tenancy import OrgContext
from app.modules.approvals import service as approvals
from app.modules.audit.service import record_audit
from app.modules.auth import service as auth_service
from app.modules.auth.models import AccountToken, UserSession
from app.modules.auth.rate_limit import SlidingWindowLimiter, login_throttle
from app.modules.auth.security import hash_password, hash_token, new_token, verify_password
from app.modules.notifications import service as notifications
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
    OrganizationStatus,
)
from app.modules.users.models import User, UserStatus

# Current-password checks on a signed-in session (a stolen session must not be able to guess
# the password at full speed; QA SEC-13).
password_change_limiter = SlidingWindowLimiter("password_change", 5, 15 * 60)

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
    if len(set(password.lower())) < 4:
        raise MemberRuleError("The password needs more variety (at least 4 different characters)")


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


def _require_owner_for(ctx: OrgContext, *roles: Role | None) -> None:
    """Owner-only for the owner role and for every role with approval authority."""
    if ctx.role is Role.OWNER:
        return
    if Role.OWNER in roles:
        raise PermissionDeniedError("Only an owner can grant, change or remove the owner role")
    if any(r in APPROVAL_AUTHORITY_ROLES for r in roles):
        raise PermissionDeniedError(
            "Only an owner can grant or manage roles with approval authority "
            "(finance controller, procurement manager, project manager)"
        )


def _lock_owner_memberships(db: Session, organization_id: uuid.UUID) -> None:
    """Serialize changes that could remove an owner (QA SEC-07). Always locked first and in
    id order, so two concurrent member changes cannot deadlock."""
    db.scalars(
        select(OrganizationMembership.id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.role == Role.OWNER,
        )
        .order_by(OrganizationMembership.id)
        .with_for_update()
    ).all()


def _require_actor_still_active(db: Session, ctx: OrgContext) -> None:
    status = db.scalar(
        select(OrganizationMembership.status)
        .where(OrganizationMembership.id == ctx.membership_id)
        .execution_options(populate_existing=True)
    )
    if status is not MembershipStatus.ACTIVE:
        raise PermissionDeniedError("Your membership in this organization is no longer active")


def _notify_owners_of_grant(
    db: Session, ctx: OrgContext, user: User, role: Role, *, invited: bool
) -> None:
    owners = db.scalars(
        select(OrganizationMembership.user_id).where(
            OrganizationMembership.organization_id == ctx.organization_id,
            OrganizationMembership.role == Role.OWNER,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
            OrganizationMembership.user_id != ctx.user_id,
        )
    ).all()
    if not owners:
        return
    actor = db.get(User, ctx.user_id)
    actor_name = actor.full_name if actor else "Someone"
    verb = "invited" if invited else "changed the role of"
    notifications.notify(
        db,
        organization_id=ctx.organization_id,
        user_ids=owners,
        kind="member_role_granted",
        title=f"Role granted: {user.full_name} is now {role.value.replace('_', ' ')}",
        body=f"{actor_name} {verb} {user.full_name} ({user.email}) as "
        f"{role.value.replace('_', ' ')}. If you did not expect this, review the member list.",
        dedupe_key=f"role-grant:{uuid.uuid4().hex}",
        entity_type="user",
        entity_id=user.id,
        link="/settings/members",
        email=False,
    )


def invite(
    db: Session, ctx: OrgContext, *, email: str, full_name: str, role: Role
) -> tuple[OrganizationMembership, IssuedLink]:
    _require_owner_for(ctx, role)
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
    _notify_owners_of_grant(db, ctx, user, role, invited=True)
    return membership, link


def reissue_invite(db: Session, ctx: OrgContext, membership_id: uuid.UUID) -> IssuedLink:
    m = _membership(db, ctx, membership_id)
    if m.status is not MembershipStatus.INVITED:
        raise ConflictError("Only pending invitations can get a new link")
    _require_owner_for(ctx, m.role)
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
    _lock_owner_memberships(db, ctx.organization_id)
    m = _membership(db, ctx, membership_id)
    if m.user_id == ctx.user_id:
        raise MemberRuleError("You cannot change your own role or status")
    _require_owner_for(ctx, m.role, role)
    _require_actor_still_active(db, ctx)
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
    if role is not None and before["role"] is not role:
        _notify_owners_of_grant(db, ctx, db.get_one(User, m.user_id), role, invited=False)
    return m


def password_reset_link(db: Session, ctx: OrgContext, membership_id: uuid.UUID) -> IssuedLink:
    # The credential is global to the person, not to this organization (D-68).
    if ctx.role is not Role.OWNER:
        raise PermissionDeniedError("Only an owner can issue password reset links")
    m = _membership(db, ctx, membership_id)
    if m.user_id == ctx.user_id:
        raise MemberRuleError("Change your own password from your account page")
    if m.status is not MembershipStatus.ACTIVE:
        raise MemberRuleError("Only active members can be sent a password reset link")
    elsewhere = db.scalar(
        select(func.count(OrganizationMembership.id)).where(
            OrganizationMembership.user_id == m.user_id,
            OrganizationMembership.organization_id != ctx.organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
        )
    )
    if elsewhere:
        raise MemberRuleError(
            "This account belongs to other organizations too, so its password cannot be reset "
            "from here. The person must change it themselves from their account page."
        )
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
    else:
        # Existing account: the link alone must never sign anyone in as that person, so the
        # account's current password is required (QA SEC-01). Attempts share the sign-in
        # throttle for that email, so the link cannot be used to guess the password.
        if not password:
            raise MemberRuleError(
                "This email address already has an account. Enter that account's current "
                "password to join the organization."
            )
        login_throttle.check(user.email, None)
        if not verify_password(user.password_hash, password):
            login_throttle.record_failure(user.email, None)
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
    auth_service.record_account_event(db, user, "auth.password_reset")
    return user


def change_password(
    db: Session, user: User, current_session_id: uuid.UUID, current: str, new: str
) -> None:
    password_change_limiter.hit(str(user.id), "Too many password change attempts. Try again later.")
    if not verify_password(user.password_hash, current):
        raise MemberRuleError("The current password is not correct")
    check_password(new, user.email)
    if verify_password(user.password_hash, new):
        raise MemberRuleError("The new password must be different from the current one")
    user.password_hash = hash_password(new)
    _revoke_all_sessions(db, user.id, keep=current_session_id)
    auth_service.record_account_event(db, user, "auth.password_changed")


def _revoke_all_sessions(db: Session, user_id: uuid.UUID, keep: uuid.UUID | None = None) -> None:
    stmt = (
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    if keep is not None:
        stmt = stmt.where(UserSession.id != keep)
    db.execute(stmt)


class InvalidTimezoneError(AppError):
    status_code = 422
    code = "invalid_timezone"


def valid_timezone(tz: str | None) -> str:
    if not tz or tz not in available_timezones():
        raise InvalidTimezoneError(
            f"Unknown timezone '{tz or ''}': use an IANA name such as America/Chicago"
        )
    ZoneInfo(tz)
    return tz


def create_organization(
    db: Session, user: User, *, name: str, legal_name: str | None, timezone: str, currency: str
) -> Organization:
    # Lock the user row so parallel requests cannot all pass the cap check (QA SEC-11).
    db.scalars(select(User.id).where(User.id == user.id).with_for_update()).one()
    owned = db.scalar(
        select(func.count(OrganizationMembership.id)).where(
            OrganizationMembership.user_id == user.id,
            OrganizationMembership.role == Role.OWNER,
        )
    )
    limit = get_settings().max_owned_organizations
    if (owned or 0) >= limit:
        raise MemberRuleError(
            f"You already own {limit} organizations, the most this installation allows"
        )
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
