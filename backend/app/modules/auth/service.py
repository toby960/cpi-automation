"""Authentication use cases: login, logout, session resolution, organization switch."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, NotFoundError
from app.core.permissions import Role
from app.modules.audit.models import ActorType
from app.modules.audit.service import record_audit
from app.modules.auth.models import UserSession
from app.modules.auth.rate_limit import login_throttle
from app.modules.auth.security import (
    hash_password,
    hash_token,
    new_token,
    password_needs_rehash,
    verify_password,
)
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
    OrganizationStatus,
)
from app.modules.users.models import User, UserStatus

LAST_SEEN_RESOLUTION = timedelta(minutes=5)


class AuthenticationError(AppError):
    status_code = 401
    code = "unauthenticated"


@dataclass(frozen=True)
class IssuedSession:
    user_session: UserSession
    user: User
    session_token: str
    csrf_token: str


@dataclass(frozen=True)
class ActiveMembership:
    membership: OrganizationMembership
    organization: Organization


def _now() -> datetime:
    return datetime.now(UTC)


def active_memberships(db: Session, user_id: uuid.UUID) -> list[ActiveMembership]:
    rows = db.execute(
        select(OrganizationMembership, Organization)
        .join(Organization, Organization.id == OrganizationMembership.organization_id)
        .where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
            Organization.status == OrganizationStatus.ACTIVE,
        )
        .order_by(OrganizationMembership.created_at, Organization.name)
    ).all()
    return [ActiveMembership(m, o) for m, o in rows]


def find_active_membership(
    db: Session, user_id: uuid.UUID, organization_id: uuid.UUID
) -> ActiveMembership | None:
    for item in active_memberships(db, user_id):
        if item.organization.id == organization_id:
            return item
    return None


def record_account_event(
    db: Session,
    user: User,
    action: str,
    *,
    reason: str | None = None,
    actor_type: ActorType = ActorType.USER,
) -> None:
    """Audit an account-level security event (failed sign-in, password change/reset) in every
    organization the person is an active member of, so each tenant's admins and auditors can
    see it (QA SEC-14). Without memberships the row has no organization (platform log only)."""
    org_ids: list[uuid.UUID | None] = [m.organization.id for m in active_memberships(db, user.id)]
    for org_id in org_ids or [None]:
        record_audit(
            db,
            action=action,
            entity_type="user",
            entity_id=user.id,
            organization_id=org_id,
            actor_type=actor_type,
            actor_id=user.id,
            reason=reason,
        )


def login(
    db: Session,
    *,
    email: str,
    password: str,
    client_ip: str | None,
    user_agent: str | None,
) -> IssuedSession:
    login_throttle.check(email, client_ip)

    user = db.scalars(select(User).where(User.email == email)).one_or_none()
    password_ok = verify_password(user.password_hash if user else None, password)

    if user is None or not password_ok or user.status is not UserStatus.ACTIVE:
        login_throttle.record_failure(email, client_ip)
        reason = "disabled_user" if user and password_ok else "invalid_credentials"
        if user is not None:
            record_account_event(db, user, "auth.login_failed", reason=reason)
        else:
            record_audit(
                db,
                action="auth.login_failed",
                entity_type="user",
                entity_id=None,
                actor_type=ActorType.SYSTEM,
                reason=reason,
            )
        db.commit()
        # One generic message for every failure: no account enumeration.
        raise AuthenticationError("Invalid email or password")

    login_throttle.reset(email)
    if user.password_hash and password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    return start_session(db, user, user_agent)


def start_session(
    db: Session,
    user: User,
    user_agent: str | None,
    active_org_id: uuid.UUID | None = None,
    *,
    action: str = "auth.login",
) -> IssuedSession:
    """Create a server-side session (after a password check or an accepted invitation)."""
    memberships = active_memberships(db, user.id)
    if active_org_id is None or not any(m.organization.id == active_org_id for m in memberships):
        active_org_id = memberships[0].organization.id if memberships else None
    session_token, csrf_token = new_token(), new_token()
    settings = get_settings()
    user_session = UserSession(
        token_hash=hash_token(session_token),
        csrf_token_hash=hash_token(csrf_token),
        user_id=user.id,
        active_organization_id=active_org_id,
        expires_at=_now() + timedelta(minutes=settings.session_expire_minutes),
        last_seen_at=_now(),
        user_agent=(user_agent or "")[:255] or None,
    )
    db.add(user_session)
    user.last_login_at = _now()
    record_audit(
        db,
        action=action,
        entity_type="user",
        entity_id=user.id,
        organization_id=active_org_id,
        actor_id=user.id,
    )
    db.commit()
    return IssuedSession(user_session, user, session_token, csrf_token)


def resolve_session(db: Session, session_token: str) -> tuple[UserSession, User]:
    row = db.execute(
        select(UserSession, User)
        .join(User, User.id == UserSession.user_id)
        .where(UserSession.token_hash == hash_token(session_token))
    ).one_or_none()
    if row is None:
        raise AuthenticationError("Authentication required")
    user_session, user = row
    now = _now()
    if (
        user_session.revoked_at is not None
        or user_session.expires_at <= now
        or user.status is not UserStatus.ACTIVE
    ):
        raise AuthenticationError("Session expired. Please sign in again.")
    if user_session.last_seen_at is None or now - user_session.last_seen_at > LAST_SEEN_RESOLUTION:
        user_session.last_seen_at = now
        db.commit()
    return user_session, user


def logout(db: Session, user_session: UserSession) -> None:
    user_session.revoked_at = _now()
    record_audit(
        db,
        action="auth.logout",
        entity_type="user",
        entity_id=user_session.user_id,
        organization_id=user_session.active_organization_id,
        actor_id=user_session.user_id,
    )
    db.commit()


def switch_organization(
    db: Session, user_session: UserSession, organization_id: uuid.UUID
) -> ActiveMembership:
    membership = find_active_membership(db, user_session.user_id, organization_id)
    if membership is None:
        # Same response whether the org does not exist or the user is not a member.
        raise NotFoundError("Organization not found")
    user_session.active_organization_id = organization_id
    record_audit(
        db,
        action="auth.organization_switched",
        entity_type="organization",
        entity_id=organization_id,
        organization_id=organization_id,
        actor_id=user_session.user_id,
    )
    db.commit()
    return membership


def role_of(membership: OrganizationMembership) -> Role:
    return Role(membership.role)
