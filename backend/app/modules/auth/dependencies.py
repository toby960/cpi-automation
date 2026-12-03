"""FastAPI dependencies: authenticated session, CSRF, and organization context.

CSRF: every authenticated request with an unsafe method must send the
X-CSRF-Token header matching the token issued at login (synchronizer token
stored hashed on the session). This is enforced centrally here, so a new
mutating endpoint cannot forget it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import AppError, PermissionDeniedError
from app.core.logging import actor_id_var, organization_id_var
from app.core.permissions import PROJECT_SCOPED_ROLES, Permission
from app.core.tenancy import OrgContext
from app.modules.auth.models import UserSession
from app.modules.auth.security import token_matches
from app.modules.auth.service import AuthenticationError, find_active_membership, resolve_session
from app.modules.projects.access import accessible_project_ids
from app.modules.users.models import User

SESSION_COOKIE = "cpa_session"
CSRF_COOKIE = "cpa_csrf"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class CSRFError(AppError):
    status_code = 403
    code = "csrf_failed"


class NoActiveOrganizationError(AppError):
    status_code = 403
    code = "no_active_organization"


@dataclass(frozen=True)
class AuthState:
    user_session: UserSession
    user: User


DbSession = Annotated[Session, Depends(get_db)]


def get_current_auth(request: Request, db: DbSession) -> AuthState:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise AuthenticationError("Authentication required")
    user_session, user = resolve_session(db, token)

    if request.method not in SAFE_METHODS:
        header = request.headers.get(CSRF_HEADER, "")
        if not header or not token_matches(header, user_session.csrf_token_hash):
            raise CSRFError("Missing or invalid CSRF token")

    actor_id_var.set(str(user.id))
    return AuthState(user_session, user)


CurrentAuth = Annotated[AuthState, Depends(get_current_auth)]


def get_org_context(auth: CurrentAuth, db: DbSession) -> OrgContext:
    org_id = auth.user_session.active_organization_id
    active = find_active_membership(db, auth.user.id, org_id) if org_id else None
    if active is None:
        raise NoActiveOrganizationError("No active organization for this session")
    organization_id_var.set(str(org_id))
    role = active.membership.role
    project_ids = (
        accessible_project_ids(db, active.organization.id, auth.user.id)
        if role in PROJECT_SCOPED_ROLES
        else frozenset()
    )
    return OrgContext(
        organization_id=active.organization.id,
        user_id=auth.user.id,
        role=role,
        membership_id=active.membership.id,
        project_ids=project_ids,
    )


OrgCtx = Annotated[OrgContext, Depends(get_org_context)]


def require(permission: Permission) -> Callable[[OrgContext], OrgContext]:
    """Dependency factory: resolve the org context and require a permission."""

    def dependency(ctx: OrgCtx) -> OrgContext:
        if not ctx.can(permission):
            raise PermissionDeniedError("You do not have permission to perform this action")
        return ctx

    return dependency
