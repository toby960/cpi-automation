"""Member management, invitations, password resets, organization creation and control
settings (completion pass)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.auth.models import AccountToken
from app.modules.organizations.models import Organization
from app.modules.users.models import User
from tests.factories import PASSWORD, login, make_member, make_org

pytestmark = pytest.mark.db
API = "/api/v1"
NEW_PASSWORD = "a-long-new-passphrase-2026"


def token_of(link: str) -> str:
    assert "#token=" in link
    return link.split("#token=", 1)[1]


def signed_out(api: TestClient) -> TestClient:
    api.cookies.clear()
    api.headers.pop("x-csrf-token", None)
    return api


@pytest.fixture
def org(db: Session) -> Organization:
    return make_org(db, "Members Org")


def as_role(api: TestClient, db: Session, org: Organization, role: Role) -> User:
    user = make_member(db, org, role, full_name=f"{role.value} person")
    signed_out(api)
    login(api, user)
    return user


def invite(api: TestClient, email: str, role: str = "ap_specialist", expect: int = 201) -> Any:
    r = api.post(
        f"{API}/organizations/current/members",
        json={"email": email, "full_name": "New Person", "role": role},
    )
    assert r.status_code == expect, r.text
    return r.json()


def test_invite_accept_and_sign_in(api: TestClient, db: Session, org: Organization) -> None:
    as_role(api, db, org, Role.ADMIN)
    out = invite(api, "new.person@example.test")
    assert out["link"].startswith("http") and "copy this link" in out["note"].lower()
    stored = db.scalars(select(AccountToken)).one()
    assert stored.token_hash != token_of(out["link"])  # only the hash is stored
    members = api.get(f"{API}/organizations/current/members").json()["items"]
    assert {m["email"]: m["status"] for m in members}["new.person@example.test"] == "invited"
    invite(api, "NEW.person@example.test", expect=409)  # already invited (case-insensitive)

    signed_out(api)
    weak = api.post(
        f"{API}/auth/accept-invite", json={"token": token_of(out["link"]), "password": "short"}
    )
    assert weak.status_code == 422
    # A failed attempt does not consume the link (validation runs in the same transaction).
    ok = api.post(
        f"{API}/auth/accept-invite",
        json={"token": token_of(out["link"]), "password": NEW_PASSWORD, "full_name": "Nadia New"},
    )
    assert ok.status_code == 200, ok.text
    me = ok.json()
    assert me["user"]["full_name"] == "Nadia New"
    assert me["active_organization"]["role"] == "ap_specialist"
    again = api.post(
        f"{API}/auth/accept-invite", json={"token": token_of(out["link"]), "password": NEW_PASSWORD}
    )
    assert again.status_code == 400 and again.json()["error"]["code"] == "invalid_token"
    signed_out(api)
    r = api.post(
        f"{API}/auth/login", json={"email": "new.person@example.test", "password": NEW_PASSWORD}
    )
    assert r.status_code == 200
    actions = set(db.scalars(select(AuditLog.action)))
    assert {"member.invited", "member.invite_accepted", "auth.login_via_invite"} <= actions


def test_existing_user_joins_with_current_password(
    api: TestClient, db: Session, org: Organization
) -> None:
    other = make_org(db, "Another org")
    existing = make_member(db, other, Role.PROJECT_MANAGER, email="pm.elsewhere@example.test")
    as_role(api, db, org, Role.OWNER)
    out = invite(api, "pm.elsewhere@example.test", role="project_manager")
    signed_out(api)
    bad = api.post(
        f"{API}/auth/accept-invite",
        json={"token": token_of(out["link"]), "password": "wrong-password-123"},
    )
    assert bad.status_code == 422  # never overwrites an existing account's password
    # The link alone never signs anyone in as an existing account (QA SEC-01).
    bare = api.post(f"{API}/auth/accept-invite", json={"token": token_of(out["link"])})
    assert bare.status_code == 422 and "current password" in bare.json()["error"]["message"]
    ok = api.post(
        f"{API}/auth/accept-invite", json={"token": token_of(out["link"]), "password": PASSWORD}
    )
    assert ok.status_code == 200
    assert len(ok.json()["memberships"]) == 2
    signed_out(api)
    login(api, existing)  # the old password still works


def test_role_and_status_rules(api: TestClient, db: Session, org: Organization) -> None:
    admin = as_role(api, db, org, Role.ADMIN)
    ap = make_member(db, org, Role.AP_SPECIALIST)
    owner = make_member(db, org, Role.OWNER)
    mid = {
        m["user_id"]: m["membership_id"]
        for m in api.get(f"{API}/organizations/current/members").json()["items"]
    }

    def patch(user: User, body: dict[str, Any], expect: int) -> Any:
        r = api.patch(f"{API}/organizations/current/members/{mid[str(user.id)]}", json=body)
        assert r.status_code == expect, r.text
        return r.json()

    # Admins manage only roles without approval authority (TRIAGE decision 1).
    assert patch(ap, {"role": "auditor", "reason": "Moved to audit"}, 200)["role"] == "auditor"
    patch(ap, {"role": "finance_controller", "reason": "Promotion"}, 403)
    patch(ap, {"role": "owner"}, 403)  # only an owner grants owner
    patch(owner, {"status": "disabled"}, 403)  # admin cannot touch an owner
    patch(admin, {"role": "auditor"}, 422)  # nobody changes themselves
    invite(api, "x@example.test", role="owner", expect=403)

    # The disabled member's sessions end immediately.
    signed_out(api)
    login(api, ap)
    assert api.get(f"{API}/users/me").status_code == 200
    ap_client_cookies = dict(api.cookies)
    signed_out(api)
    login(api, admin)
    patch(ap, {"status": "disabled", "reason": "Left the company"}, 200)
    signed_out(api)
    for k, v in ap_client_cookies.items():
        api.cookies.set(k, v)
    assert api.get(f"{API}/organizations/current").status_code in (401, 403)
    signed_out(api)
    r = api.post(f"{API}/auth/login", json={"email": ap.email, "password": PASSWORD})
    assert r.status_code == 200 and r.json()["active_organization"] is None  # no active orgs left


def test_owner_role_is_protected(api: TestClient, db: Session, org: Organization) -> None:
    owner = as_role(api, db, org, Role.OWNER)
    second = make_member(db, org, Role.OWNER)
    mid = {
        m["user_id"]: m["membership_id"]
        for m in api.get(f"{API}/organizations/current/members").json()["items"]
    }
    r = api.patch(
        f"{API}/organizations/current/members/{mid[str(second.id)]}", json={"role": "admin"}
    )
    assert r.status_code == 200
    signed_out(api)
    login(api, second)  # now an admin: cannot touch the remaining owner
    r = api.patch(
        f"{API}/organizations/current/members/{mid[str(owner.id)]}", json={"status": "disabled"}
    )
    assert r.status_code == 403
    # An owner may disable another owner while at least one active owner remains.
    signed_out(api)
    login(api, owner)
    third = make_member(db, org, Role.OWNER)
    mid = {
        m["user_id"]: m["membership_id"]
        for m in api.get(f"{API}/organizations/current/members").json()["items"]
    }
    r = api.patch(
        f"{API}/organizations/current/members/{mid[str(third.id)]}", json={"status": "disabled"}
    )
    assert r.status_code == 200  # owner still remains
    signed_out(api)
    login(api, owner)


def test_password_reset_and_change(api: TestClient, db: Session, org: Organization) -> None:
    as_role(api, db, org, Role.OWNER)
    ap = make_member(db, org, Role.AP_SPECIALIST)
    mid = next(
        m["membership_id"]
        for m in api.get(f"{API}/organizations/current/members").json()["items"]
        if m["user_id"] == str(ap.id)
    )
    link = api.post(f"{API}/organizations/current/members/{mid}/password-reset").json()["link"]
    signed_out(api)
    login(api, ap)  # an existing session...
    ap_cookies = dict(api.cookies)
    signed_out(api)
    r = api.post(
        f"{API}/auth/reset-password", json={"token": token_of(link), "password": NEW_PASSWORD}
    )
    assert r.status_code == 200
    for k, v in ap_cookies.items():
        api.cookies.set(k, v)
    assert api.get(f"{API}/users/me").status_code == 401  # ...is ended by the reset
    signed_out(api)
    assert (
        api.post(f"{API}/auth/login", json={"email": ap.email, "password": PASSWORD}).status_code
        == 401
    )
    login(api, ap, NEW_PASSWORD)
    bad = api.post(
        f"{API}/auth/change-password",
        json={"current_password": "nope", "new_password": "another-long-passphrase"},
    )
    assert bad.status_code == 422
    ok = api.post(
        f"{API}/auth/change-password",
        json={"current_password": NEW_PASSWORD, "new_password": "another-long-passphrase"},
    )
    assert ok.status_code == 200
    assert api.get(f"{API}/users/me").status_code == 200  # the current session survives
    # Site supervisors cannot manage members at all.
    signed_out(api)
    as_role(api, db, org, Role.SITE_SUPERVISOR)
    assert api.post(f"{API}/organizations/current/members/{mid}/password-reset").status_code == 403


def test_create_organization(api: TestClient, db: Session, org: Organization) -> None:
    as_role(api, db, org, Role.AP_SPECIALIST)
    r = api.post(
        f"{API}/organizations", json={"name": "Fresh Builders", "timezone": "America/Denver"}
    )
    assert r.status_code == 201, r.text
    me = r.json()
    assert me["active_organization"]["organization_name"] == "Fresh Builders"
    assert me["active_organization"]["role"] == "owner"
    policies = api.get(f"{API}/approval-policies").json()
    assert (
        len(policies["items"] if isinstance(policies, dict) else policies) >= 4
    )  # defaults installed
    bad = api.post(f"{API}/organizations", json={"name": "X Co", "timezone": "Mars/Base"})
    assert bad.status_code == 422


def test_control_settings_are_validated_audited_and_used(
    api: TestClient, db: Session, org: Organization
) -> None:
    as_role(api, db, org, Role.FINANCE_CONTROLLER)
    view = api.get(f"{API}/organizations/current/settings").json()
    assert view["settings"]["matching"]["price_tolerance_pct"] == "2"
    body = {**view["settings"], "reason": "Agreed with the controller"}
    assert (
        api.put(f"{API}/organizations/current/settings", json=body).status_code == 403
    )  # org:manage
    signed_out(api)
    as_role(api, db, org, Role.ADMIN)
    body["matching"] = {**body["matching"], "price_tolerance_pct": "60"}
    assert api.put(f"{API}/organizations/current/settings", json=body).status_code == 422
    body["matching"]["price_tolerance_pct"] = "5"
    out = api.put(f"{API}/organizations/current/settings", json=body).json()
    assert out["settings"]["matching"]["price_tolerance_pct"] == "5"
    assert out["matching_policy_version"] != view["matching_policy_version"]
    audit = db.scalars(
        select(AuditLog).where(AuditLog.action == "organization.settings_changed")
    ).one()
    assert audit.before_json == {"matching": {"price_tolerance_pct": "2"}}
    assert audit.after_json["matching"] == {"price_tolerance_pct": "5"}
    assert audit.reason == "Agreed with the controller"
    from app.modules.invoices.service import _policy

    db.refresh(org)
    assert str(_policy(org).price_tolerance_pct) == "5"


def test_last_active_owner_rule_in_service(db: Session, org: Organization) -> None:
    """Unreachable through the API today (only owners manage owners, never themselves), so
    the defence-in-depth rule is checked at the service level."""
    from app.core.tenancy import OrgContext
    from app.modules.organizations import members
    from app.modules.organizations.models import MembershipStatus, OrganizationMembership

    only_owner = make_member(db, org, Role.OWNER)
    m = db.scalars(
        select(OrganizationMembership).where(OrganizationMembership.user_id == only_owner.id)
    ).one()
    ghost_owner = OrgContext(org.id, make_member(db, org, Role.ADMIN).id, Role.OWNER, m.id)
    with pytest.raises(members.MemberRuleError, match="at least one active owner"):
        members.update_member(
            db, ghost_owner, m.id, role=None, status=MembershipStatus.DISABLED, reason=None
        )
