from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.core.tenancy import OrgContext
from app.modules.audit.models import ActorType, AuditLog
from app.modules.audit.service import record_audit
from app.modules.organizations.models import MembershipStatus, OrganizationStatus
from tests.factories import add_member, login, make_member, make_org, make_user

pytestmark = pytest.mark.db


# --- Audit log immutability (D-16) -------------------------------------------------------


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_logs SET action = 'tampered'",
        "DELETE FROM audit_logs",
        "TRUNCATE audit_logs",
    ],
)
def test_audit_log_is_append_only(db: Session, statement: str) -> None:
    org = make_org(db)
    record_audit(
        db,
        action="test.event",
        entity_type="organization",
        entity_id=org.id,
        organization_id=org.id,
        actor_type=ActorType.SYSTEM,
    )
    db.flush()
    with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
        db.execute(text(statement))
    assert db.query(AuditLog).filter_by(action="test.event").count() == 1


def test_audit_redacts_sensitive_values(db: Session) -> None:
    org = make_org(db)
    entry = record_audit(
        db,
        action="vendor.updated",
        entity_type="vendor",
        entity_id=org.id,
        organization_id=org.id,
        actor_type=ActorType.SYSTEM,
        before={"display_name": "Old", "tax_identifier": "12-3456789"},
        after={"display_name": "New", "tax_identifier": "98-7654321"},
    )
    db.flush()
    assert entry.after_json == {"display_name": "New", "tax_identifier": "[REDACTED]"}
    assert "12-3456789" not in str(entry.before_json)


def test_audit_from_context_records_org_and_actor(db: Session) -> None:
    org = make_org(db)
    user = make_member(db, org, Role.ADMIN)
    ctx = OrgContext(
        organization_id=org.id, user_id=user.id, role=Role.ADMIN, membership_id=user.id
    )
    entry = record_audit(db, ctx=ctx, action="x", entity_type="organization", entity_id=org.id)
    assert (entry.organization_id, entry.actor_id, entry.actor_type) == (
        org.id,
        user.id,
        ActorType.USER,
    )


# --- Cross-tenant isolation (scenario 8) --------------------------------------------------


def test_members_list_is_scoped_to_active_org(api: TestClient, db: Session) -> None:
    org_a, org_b = make_org(db, "Org A"), make_org(db, "Org B")
    admin_a = make_member(db, org_a, Role.ADMIN, full_name="Admin A")
    make_member(db, org_b, Role.ADMIN, full_name="Admin B")
    make_member(db, org_b, Role.AUDITOR, full_name="Auditor B")

    login(api, admin_a)
    body = api.get("/api/v1/organizations/current/members").json()

    assert body["total"] == 1
    assert [m["full_name"] for m in body["items"]] == ["Admin A"]
    assert api.get("/api/v1/organizations/current").json()["id"] == str(org_a.id)


def test_cannot_switch_into_foreign_org(api: TestClient, db: Session) -> None:
    org_a, org_b = make_org(db), make_org(db)
    user = make_member(db, org_a, Role.ADMIN)
    login(api, user)

    foreign = api.post("/api/v1/auth/switch-organization", json={"organization_id": str(org_b.id)})
    missing = api.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": "00000000-0000-0000-0000-000000000000"},
    )

    # Identical "not found" for a foreign org and a nonexistent one: no existence disclosure.
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["error"]["message"] == missing.json()["error"]["message"]
    assert api.get("/api/v1/organizations/current").json()["id"] == str(org_a.id)


def test_multi_org_user_switches_and_gets_role_of_that_org(api: TestClient, db: Session) -> None:
    org_a, org_b = make_org(db, "Org A"), make_org(db, "Org B")
    user = make_user(db)
    add_member(db, org_a, user, Role.ADMIN)
    add_member(db, org_b, user, Role.AUDITOR)
    login(api, user)

    switched = api.post("/api/v1/auth/switch-organization", json={"organization_id": str(org_b.id)})
    assert switched.status_code == 200
    assert switched.json()["active_organization"]["role"] == "auditor"
    assert api.get("/api/v1/organizations/current").json()["id"] == str(org_b.id)
    assert len(switched.json()["memberships"]) == 2


def test_disabled_membership_loses_access_immediately(api: TestClient, db: Session) -> None:
    org = make_org(db)
    user = make_user(db)
    membership = add_member(db, org, user, Role.ADMIN)
    login(api, user)
    assert api.get("/api/v1/organizations/current").status_code == 200

    membership.status = MembershipStatus.DISABLED
    db.flush()
    assert api.get("/api/v1/organizations/current").status_code == 403


def test_suspended_org_is_inaccessible(api: TestClient, db: Session) -> None:
    org = make_org(db)
    user = make_member(db, org, Role.OWNER)
    login(api, user)
    org.status = OrganizationStatus.SUSPENDED
    db.flush()
    assert api.get("/api/v1/organizations/current").status_code == 403


# --- Role enforcement on endpoints ---------------------------------------------------------


def test_site_supervisor_cannot_list_members(api: TestClient, db: Session) -> None:
    user = make_member(db, make_org(db), Role.SITE_SUPERVISOR)
    login(api, user)
    response = api.get("/api/v1/organizations/current/members")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"


def test_members_sort_is_allowlisted_and_paginated(api: TestClient, db: Session) -> None:
    org = make_org(db)
    admin = make_member(db, org, Role.ADMIN, full_name="Zed Admin")
    make_member(db, org, Role.AUDITOR, full_name="Amy Auditor")
    make_member(db, org, Role.AP_SPECIALIST, full_name="Mo AP")
    login(api, admin)

    page = api.get("/api/v1/organizations/current/members?sort=-full_name&limit=2").json()
    assert [m["full_name"] for m in page["items"]] == ["Zed Admin", "Mo AP"]
    assert page["total"] == 3

    bad = api.get("/api/v1/organizations/current/members?sort=password_hash")
    assert bad.status_code == 422
    assert "password_hash" not in bad.json()["error"]["details"]["allowed"]
