from __future__ import annotations

import uuid

import pytest

from app.core.errors import PermissionDeniedError
from app.core.permissions import ROLE_PERMISSIONS, Permission, Role, has_permission
from app.core.tenancy import OrgContext, TenantRepository

P = Permission


def test_every_role_has_a_policy() -> None:
    assert set(ROLE_PERMISSIONS) == set(Role)


def test_auditor_is_read_only() -> None:
    writes = {p for p in ROLE_PERMISSIONS[Role.AUDITOR] if p.value.endswith(":manage")}
    assert writes == set()


@pytest.mark.parametrize("role", [r for r in Role if r not in (Role.OWNER, Role.ADMIN)])
def test_only_owner_and_admin_manage_members_and_org(role: Role) -> None:
    assert not has_permission(role, P.MEMBERS_MANAGE)
    assert not has_permission(role, P.ORG_MANAGE)


@pytest.mark.parametrize(
    ("role", "permission", "expected"),
    [
        (Role.SITE_SUPERVISOR, P.VENDORS_READ, False),
        (Role.SITE_SUPERVISOR, P.PROJECTS_READ, True),
        (Role.SITE_SUPERVISOR, P.PROJECTS_READ_ALL, False),
        (Role.PROJECT_MANAGER, P.PROJECTS_READ_ALL, False),
        (Role.PROJECT_MANAGER, P.VENDORS_MANAGE, False),
        (Role.AP_SPECIALIST, P.VENDORS_MANAGE, False),
        (Role.AP_SPECIALIST, P.AUDIT_READ, False),
        (Role.PROCUREMENT_MANAGER, P.VENDORS_MANAGE, True),
        (Role.PROCUREMENT_MANAGER, P.BUDGETS_MANAGE, False),
        (Role.FINANCE_CONTROLLER, P.BUDGETS_MANAGE, True),
        (Role.FINANCE_CONTROLLER, P.MATERIALS_MANAGE, False),
        (Role.AUDITOR, P.AUDIT_READ, True),
    ],
)
def test_permission_matrix(role: Role, permission: Permission, expected: bool) -> None:
    assert has_permission(role, permission) is expected


def _ctx(role: Role) -> OrgContext:
    return OrgContext(
        organization_id=uuid.uuid4(), user_id=uuid.uuid4(), role=role, membership_id=uuid.uuid4()
    )


def test_project_scoping_flag() -> None:
    assert _ctx(Role.SITE_SUPERVISOR).is_project_scoped
    assert _ctx(Role.PROJECT_MANAGER).is_project_scoped
    assert not _ctx(Role.AP_SPECIALIST).is_project_scoped


def test_require_raises_permission_denied() -> None:
    with pytest.raises(PermissionDeniedError):
        _ctx(Role.AUDITOR).require(P.VENDORS_MANAGE)


def test_tenant_repository_requires_context() -> None:
    with pytest.raises(TypeError):
        TenantRepository(session=None, ctx=None)  # type: ignore[arg-type]
