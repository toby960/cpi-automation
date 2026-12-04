from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import PermissionDeniedError as PermissionDenied
from app.core.permissions import ROLE_PERMISSIONS, Permission, Role
from app.modules.auth import service
from app.modules.auth.dependencies import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    CurrentAuth,
)
from app.modules.organizations import members
from app.modules.users.models import User

router = APIRouter(tags=["auth"])

DbSession = Annotated[Session, Depends(get_db)]


class LoginRequest(BaseModel):
    # A plain bounded string: lookup is an exact case-insensitive match (citext),
    # so full RFC validation adds nothing at login.
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class SwitchOrganizationRequest(BaseModel):
    organization_id: uuid.UUID


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str


class MembershipOut(BaseModel):
    organization_id: uuid.UUID
    organization_name: str
    role: Role
    is_demo: bool


class ActiveOrganizationOut(MembershipOut):
    permissions: list[Permission]


class MeResponse(BaseModel):
    user: UserOut
    active_organization: ActiveOrganizationOut | None
    memberships: list[MembershipOut]
    csrf_token: str | None = Field(
        default=None, description="Returned only by login; also set as a readable cookie."
    )


class LogoutResponse(BaseModel):
    status: Literal["signed_out"]


def build_me(
    db: Session, user: User, active_org_id: uuid.UUID | None, csrf_token: str | None = None
) -> MeResponse:
    memberships = service.active_memberships(db, user.id)
    items = [
        MembershipOut(
            organization_id=m.organization.id,
            organization_name=m.organization.name,
            role=m.membership.role,
            is_demo=m.organization.is_demo,
        )
        for m in memberships
    ]
    active = next((i for i in items if i.organization_id == active_org_id), None)
    return MeResponse(
        user=UserOut(id=user.id, email=user.email, full_name=user.full_name),
        active_organization=(
            ActiveOrganizationOut(
                **active.model_dump(), permissions=sorted(ROLE_PERMISSIONS[active.role])
            )
            if active
            else None
        ),
        memberships=items,
        csrf_token=csrf_token,
    )


def _set_auth_cookies(response: Response, session_token: str, csrf_token: str) -> None:
    settings = get_settings()
    max_age = settings.session_expire_minutes * 60
    secure = settings.is_production_like
    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=max_age,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    # Readable by the SPA so it can echo the value in the X-CSRF-Token header.
    response.set_cookie(
        CSRF_COOKIE, csrf_token, max_age=max_age, httponly=False, secure=secure, samesite="lax"
    )


@router.post("/auth/login", response_model=MeResponse)
def login(body: LoginRequest, request: Request, response: Response, db: DbSession) -> MeResponse:
    issued = service.login(
        db,
        email=body.email.strip(),
        password=body.password,
        client_ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    _set_auth_cookies(response, issued.session_token, issued.csrf_token)
    return build_me(db, issued.user, issued.user_session.active_organization_id, issued.csrf_token)


@router.post("/auth/logout", response_model=LogoutResponse)
def logout(auth: CurrentAuth, response: Response, db: DbSession) -> LogoutResponse:
    service.logout(db, auth.user_session)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return LogoutResponse(status="signed_out")


@router.post("/auth/switch-organization", response_model=MeResponse, status_code=status.HTTP_200_OK)
def switch_organization(
    body: SwitchOrganizationRequest, auth: CurrentAuth, db: DbSession
) -> MeResponse:
    service.switch_organization(db, auth.user_session, body.organization_id)
    return build_me(db, auth.user, body.organization_id)


@router.get("/users/me", response_model=MeResponse)
def me(auth: CurrentAuth, db: DbSession) -> MeResponse:
    return build_me(db, auth.user, auth.user_session.active_organization_id)


# --- Invitations, password reset, password change, new organization ---------------------------


class AcceptInviteRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str | None = Field(default=None, max_length=256)
    full_name: str | None = Field(default=None, max_length=200)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class CreateOrganizationRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    legal_name: str | None = Field(default=None, max_length=300)
    timezone: str = Field(default="America/Chicago", max_length=64)
    default_currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")


@router.post("/auth/accept-invite", response_model=MeResponse)
def accept_invite(
    body: AcceptInviteRequest, request: Request, response: Response, db: DbSession
) -> MeResponse:
    """Public: the link proves the invitation. Activates the membership and signs in."""
    user, org_id = members.accept_invite(db, body.token, body.password, body.full_name)
    db.flush()
    issued = service.start_session(
        db, user, request.headers.get("user-agent"), org_id, action="auth.login_via_invite"
    )
    _set_auth_cookies(response, issued.session_token, issued.csrf_token)
    return build_me(db, user, issued.user_session.active_organization_id, issued.csrf_token)


@router.post("/auth/reset-password", response_model=LogoutResponse)
def reset_password(body: ResetPasswordRequest, db: DbSession) -> LogoutResponse:
    """Public: sets a new password from a reset link and ends every existing session."""
    members.reset_password(db, body.token, body.password)
    db.commit()
    return LogoutResponse(status="signed_out")


@router.post("/auth/change-password", response_model=MeResponse)
def change_password(body: ChangePasswordRequest, auth: CurrentAuth, db: DbSession) -> MeResponse:
    """Signed in: change your own password; your other sessions are ended."""
    members.change_password(
        db, auth.user, auth.user_session.id, body.current_password, body.new_password
    )
    db.commit()
    return build_me(db, auth.user, auth.user_session.active_organization_id)


@router.post("/organizations", response_model=MeResponse, status_code=status.HTTP_201_CREATED)
def create_organization(
    body: CreateOrganizationRequest, auth: CurrentAuth, db: DbSession
) -> MeResponse:
    """Signed in: create an organization; you become its owner and it becomes active."""
    if not get_settings().organization_signup_enabled:
        raise PermissionDenied("Creating organizations is disabled on this installation")
    org = members.create_organization(
        db,
        auth.user,
        name=body.name,
        legal_name=body.legal_name,
        timezone=body.timezone,
        currency=body.default_currency,
    )
    auth.user_session.active_organization_id = org.id
    db.commit()
    return build_me(db, auth.user, org.id)
