"""Regression tests for the security/core QA findings (the QA_SECURITY QA review SEC-01..SEC-15,
QA_PROCUREMENT PROC-04/05, QA_INVOICES INV-11, QA_APPROVALS APR-01 500 part)."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.idempotency import IdempotencyKey, run_idempotent
from app.core.middleware import MAX_JSON_BODY_BYTES
from app.core.permissions import APPROVAL_AUTHORITY_ROLES, Role
from app.core.tenancy import OrgContext
from app.modules.audit.models import AuditLog
from app.modules.notifications.models import Notification
from app.modules.organizations import members
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
)
from app.modules.users.models import User
from tests.factories import PASSWORD, add_member, login, make_member, make_org, make_user
from tests.po_helpers import World, as_user, po_body

pytestmark = pytest.mark.db
API = "/api/v1"


def token_of(link: str) -> str:
    return link.split("#token=", 1)[1]


def signed_out(api: TestClient) -> TestClient:
    api.cookies.clear()
    api.headers.pop("x-csrf-token", None)
    return api


def member_ids(api: TestClient) -> dict[str, str]:
    items = api.get(f"{API}/organizations/current/members", params={"limit": 200}).json()["items"]
    return {m["user_id"]: m["membership_id"] for m in items}


@pytest.fixture
def org(db: Session) -> Organization:
    return make_org(db, "Security Org")


# --- SEC-01: invitation of an existing account ----------------------------------------------------


def test_sec01_invite_link_alone_never_signs_in_existing_account(
    api: TestClient, db: Session, org: Organization
) -> None:
    other = make_org(db, "Victim Tenant")
    victim = make_member(db, other, Role.ADMIN, email="victim.admin@example.test")
    owner = make_member(db, org, Role.OWNER)
    login(api, owner)
    out = api.post(
        f"{API}/organizations/current/members",
        json={"email": victim.email, "full_name": "Changed Name", "role": "auditor"},
    ).json()
    signed_out(api)
    bare = api.post(
        f"{API}/auth/accept-invite", json={"token": token_of(out["link"]), "full_name": "Evil"}
    )
    assert bare.status_code == 422
    assert "cpa_session" not in bare.cookies
    db.refresh(victim)
    assert victim.full_name != "Evil"
    # Guessing is throttled with the sign-in limit for that email.
    codes = [
        api.post(
            f"{API}/auth/accept-invite",
            json={"token": token_of(out["link"]), "password": f"wrong-password-{i}"},
        ).status_code
        for i in range(6)
    ]
    assert codes == [422] * 5 + [429]


def test_sec01_existing_account_joins_with_its_password(
    api: TestClient, db: Session, org: Organization
) -> None:
    other = make_org(db, "Elsewhere")
    person = make_member(db, other, Role.AUDITOR, email="joiner@example.test")
    login(api, make_member(db, org, Role.OWNER))
    out = api.post(
        f"{API}/organizations/current/members",
        json={"email": person.email, "full_name": "Joiner", "role": "auditor"},
    ).json()
    signed_out(api)
    ok = api.post(
        f"{API}/auth/accept-invite", json={"token": token_of(out["link"]), "password": PASSWORD}
    )
    assert ok.status_code == 200, ok.text
    assert len(ok.json()["memberships"]) == 2


# --- SEC-02: password reset links -----------------------------------------------------------------


def test_sec02_only_owner_issues_reset_and_only_for_single_org_users(
    api: TestClient, db: Session, org: Organization
) -> None:
    admin = make_member(db, org, Role.ADMIN)
    owner = make_member(db, org, Role.OWNER)
    local = make_member(db, org, Role.AP_SPECIALIST)
    shared = make_member(db, org, Role.AUDITOR)
    add_member(db, make_org(db, "Second tenant"), shared, Role.ADMIN)

    login(api, admin)
    ids = member_ids(api)
    r = api.post(f"{API}/organizations/current/members/{ids[str(local.id)]}/password-reset")
    assert r.status_code == 403

    signed_out(api)
    login(api, owner)
    r = api.post(f"{API}/organizations/current/members/{ids[str(shared.id)]}/password-reset")
    assert r.status_code == 422
    assert "other organizations" in r.json()["error"]["message"]
    r = api.post(f"{API}/organizations/current/members/{ids[str(local.id)]}/password-reset")
    assert r.status_code == 200 and "#token=" in r.json()["link"]


# --- SEC-03: approval-authority roles are owner-only ----------------------------------------------


def test_sec03_approval_authority_roles_match_triage_decision() -> None:
    assert {
        Role.OWNER,
        Role.FINANCE_CONTROLLER,
        Role.PROCUREMENT_MANAGER,
        Role.PROJECT_MANAGER,
    } == APPROVAL_AUTHORITY_ROLES


@pytest.mark.parametrize(
    ("role", "admin_allowed"),
    [
        ("finance_controller", False),
        ("procurement_manager", False),
        ("project_manager", False),
        ("owner", False),
        ("admin", True),
        ("ap_specialist", True),
        ("site_supervisor", True),
        ("auditor", True),
    ],
)
def test_sec03_admin_invites_only_non_approver_roles(
    api: TestClient, db: Session, org: Organization, role: str, admin_allowed: bool
) -> None:
    login(api, make_member(db, org, Role.ADMIN))
    r = api.post(
        f"{API}/organizations/current/members",
        json={"email": f"{role}.new@example.test", "full_name": "New Person", "role": role},
    )
    assert r.status_code == (201 if admin_allowed else 403), r.text


def test_sec03_admin_cannot_promote_or_manage_approvers(
    api: TestClient, db: Session, org: Organization
) -> None:
    ap = make_member(db, org, Role.AP_SPECIALIST)
    fc = make_member(db, org, Role.FINANCE_CONTROLLER)
    login(api, make_member(db, org, Role.ADMIN))  # commits the setup (refusals roll back)
    ids = member_ids(api)
    url = f"{API}/organizations/current/members"
    assert (
        api.patch(f"{url}/{ids[str(ap.id)]}", json={"role": "project_manager"}).status_code == 403
    )
    assert api.patch(f"{url}/{ids[str(fc.id)]}", json={"role": "auditor"}).status_code == 403
    assert api.patch(f"{url}/{ids[str(fc.id)]}", json={"status": "disabled"}).status_code == 403
    assert api.patch(f"{url}/{ids[str(ap.id)]}", json={"role": "admin"}).status_code == 200


def test_sec03_owners_are_notified_of_every_role_grant(
    api: TestClient, db: Session, org: Organization
) -> None:
    owner_a = make_member(db, org, Role.OWNER, full_name="Owner A")
    owner_b = make_member(db, org, Role.OWNER, full_name="Owner B")
    admin = make_member(db, org, Role.ADMIN, full_name="Admin Person")
    ap = make_member(db, org, Role.AP_SPECIALIST, full_name="Ap Person")

    login(api, admin)
    assert (
        api.post(
            f"{API}/organizations/current/members",
            json={"email": "aud.new@example.test", "full_name": "Aud New", "role": "auditor"},
        ).status_code
        == 201
    )
    signed_out(api)
    login(api, owner_a)
    ids = member_ids(api)
    r = api.patch(
        f"{API}/organizations/current/members/{ids[str(ap.id)]}",
        json={"role": "finance_controller", "reason": "Promotion"},
    )
    assert r.status_code == 200

    def kinds(user: User) -> list[str]:
        return list(
            db.scalars(
                select(Notification.title).where(
                    Notification.user_id == user.id, Notification.kind == "member_role_granted"
                )
            )
        )

    assert len(kinds(owner_b)) == 2  # the admin's invite and owner A's promotion
    assert len(kinds(owner_a)) == 1  # the admin's invite only; not their own action
    assert any("finance controller" in t for t in kinds(owner_b))


# --- SEC-07: concurrent owner removal -------------------------------------------------------------


@pytest.fixture
def committed_owners(engine: Engine) -> Iterator[tuple[OrgContext, OrgContext]]:
    """Two owners in a committed organization (other connections must see them)."""
    with Session(engine) as s:
        org = Organization(name=f"Race Org {uuid.uuid4().hex[:6]}")
        s.add(org)
        s.flush()
        users = [
            User(email=f"race{i}.{uuid.uuid4().hex[:6]}@example.test", full_name=f"O{i}")
            for i in range(2)
        ]
        s.add_all(users)
        s.flush()
        ms = [
            OrganizationMembership(
                organization_id=org.id,
                user_id=u.id,
                role=Role.OWNER,
                status=MembershipStatus.ACTIVE,
            )
            for u in users
        ]
        s.add_all(ms)
        s.commit()
        ctxs = (
            OrgContext(org.id, users[0].id, Role.OWNER, ms[0].id),
            OrgContext(org.id, users[1].id, Role.OWNER, ms[1].id),
        )
        ids = (org.id, [u.id for u in users])
    yield ctxs
    with Session(engine) as s:
        s.execute(
            delete(OrganizationMembership).where(OrganizationMembership.organization_id == ids[0])
        )
        s.execute(delete(User).where(User.id.in_(ids[1])))
        s.execute(delete(Organization).where(Organization.id == ids[0]))
        s.commit()


def test_sec07_owner_changes_are_serialized(
    engine: Engine, committed_owners: tuple[OrgContext, OrgContext]
) -> None:
    a, b = committed_owners
    with Session(engine) as first, Session(engine) as second:
        # A disables B and keeps its transaction open.
        members.update_member(
            first, a, b.membership_id, role=None, status=MembershipStatus.DISABLED, reason="race"
        )
        # B's attempt to disable A must wait for A's transaction (not read a stale count).
        second.execute(text("SET LOCAL lock_timeout = '300ms'"))
        with pytest.raises(OperationalError, match="lock timeout"):
            members.update_member(
                second,
                b,
                a.membership_id,
                role=None,
                status=MembershipStatus.DISABLED,
                reason="race",
            )
        second.rollback()
        first.rollback()


# --- SEC-08: concurrent requests with one Idempotency-Key -----------------------------------------


@pytest.fixture
def committed_org(engine: Engine) -> Iterator[uuid.UUID]:
    with Session(engine) as s:
        org = Organization(name=f"Idem Org {uuid.uuid4().hex[:6]}")
        s.add(org)
        s.commit()
        org_id = org.id
    yield org_id
    with Session(engine) as s:
        s.execute(delete(IdempotencyKey).where(IdempotencyKey.organization_id == org_id))
        s.execute(delete(Organization).where(Organization.id == org_id))
        s.commit()


def test_sec08_concurrent_same_key_replays_instead_of_500(
    engine: Engine, committed_org: uuid.UUID
) -> None:
    ctx = OrgContext(committed_org, uuid.uuid4(), Role.PROCUREMENT_MANAGER, uuid.uuid4())
    results: list[Any] = []
    calls: list[int] = []

    def worker(delay: float) -> None:
        time.sleep(delay)
        with Session(engine) as s:

            def create() -> dict[str, Any]:
                calls.append(1)
                time.sleep(0.4)
                return {"id": "po-1"}

            try:
                results.append(
                    run_idempotent(s, ctx, "race-key-123", "po.create", {"a": 1}, create)
                )
            except Exception as exc:  # pragma: no cover - the failure mode under test
                results.append(exc)

    threads = [threading.Thread(target=worker, args=(d,)) for d in (0.0, 0.1, 0.15)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert sorted(r[1] for r in results) == [False, True, True], results
    assert all(r[0] == {"id": "po-1"} for r in results)
    assert len(calls) == 1


# --- SEC-04: PDF active content -------------------------------------------------------------------


def _pdf(catalog_extra: str = "", page_extra: str = "") -> bytes:
    stream = "BT /F1 10 Tf 50 750 Td (INVOICE) Tj ET"
    objects = [
        f"<< /Type /Catalog /Pages 2 0 R {catalog_extra} >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        f"/Resources << /Font << /F1 5 0 R >> >> {page_extra} >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def _link(action: str) -> str:
    return f"/Annots [<< /Type /Annot /Subtype /Link /Rect [0 0 10 10] /A {action} >>]"


@pytest.mark.parametrize(
    ("catalog", "page"),
    [
        ("/OpenAction << /S /Launch /F (cmd.exe) >>", ""),
        ("/OpenAction << /S /GoToR /F (\\\\\\\\evil\\\\share\\\\x.pdf) /D [0 /Fit] >>", ""),
        ("/OpenAction << /S /SubmitForm /F << /FS /URL /F (http://evil.example/) >> >>", ""),
        ("/OpenAction << /S /URI /URI (http://evil.example/x) >>", ""),
        ("/OpenAction << /S /#4Caunch /F (cmd.exe) >>", ""),  # hex-escaped name
        ("/OpenAction << /S /GoTo /D [3 0 R /Fit] /Next << /S /Launch /F (x) >> >>", ""),
        ("", _link("<< /S /Launch /F (cmd.exe) >>")),
        ("", _link("<< /S /URI /URI (file:///etc/passwd) >>")),
        ("", _link("<< /S /ImportData /F (data.fdf) >>")),
        ("", "/AA << /O << /S /URI /URI (https://tracker.example/open) >> >>"),
    ],
)
def test_sec04_pdf_actions_are_rejected(catalog: str, page: str) -> None:
    from app.modules.documents.file_checks import UnsafeFileError, check_pdf

    with pytest.raises(UnsafeFileError):
        check_pdf(_pdf(catalog, page))


@pytest.mark.parametrize(
    ("catalog", "page"),
    [
        ("", ""),
        ("/OpenAction [3 0 R /Fit]", ""),
        ("/OpenAction << /S /GoTo /D [3 0 R /Fit] >>", ""),
        ("", _link("<< /S /URI /URI (https://vendor.example/pay) >>")),
        ("", _link("<< /S /URI /URI (mailto:ar@vendor.example) >>")),
    ],
)
def test_sec04_ordinary_pdfs_still_accepted(catalog: str, page: str) -> None:
    from app.modules.documents.file_checks import check_pdf

    assert check_pdf(_pdf(catalog, page)) == 1


# --- SEC-09 / PROC-04 / PROC-05 / INV-11 / APR-01: clean 4xx instead of 500 -----------------------


def test_oversized_decimals_return_422_on_purchase_orders(api: TestClient, world: World) -> None:
    as_user(api, world.procurement)
    for qty, price in (("1e30", "1"), ("1", "99999999999999999999"), ("9" * 20, "1")):
        r = api.post(f"{API}/purchase-orders", json=po_body(world, qty, price))
        assert r.status_code == 422, (qty, price, r.text)
    # Within column range but the product overflows NUMERIC(18,2): still a 422, not a 500.
    r = api.post(f"{API}/purchase-orders", json=po_body(world, "99999999999999", "99999999.0000"))
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "validation_error"


def test_oversized_decimals_return_422_on_invoices(
    api: TestClient, world: World, db: Session
) -> None:
    org = db.get_one(Organization, world.project.organization_id)
    as_user(api, make_member(db, org, Role.AP_SPECIALIST))
    line = {
        "description": "Beam",
        "quantity": "1",
        "unit_price": "1.00",
        "unit_of_measure": "ea",
        "line_total": "1.00",
    }
    base = {
        "invoice_number": "INV-BIG-1",
        "vendor_id": world.vendor_id,
        "invoice_date": "2026-12-01",
        "total_amount": "1.00",
        "lines": [line],
    }
    for body in (
        {**base, "total_amount": "1e40"},
        {**base, "total_amount": "10000000000000000.00"},
        {**base, "lines": [{**line, "quantity": "999999999999999"}]},  # 15 integer digits
        {**base, "lines": [{**line, "line_total": "99999999999999999.99"}]},
    ):
        r = api.post(f"{API}/invoices", json=body)
        assert r.status_code == 422, r.text


def test_unknown_reference_on_invoice_line_is_not_a_500(
    api: TestClient, world: World, db: Session
) -> None:
    org = db.get_one(Organization, world.project.organization_id)
    as_user(api, make_member(db, org, Role.AP_SPECIALIST))
    r = api.post(
        f"{API}/invoices",
        json={
            "invoice_number": "INV-FK-1",
            "vendor_id": world.vendor_id,
            "invoice_date": "2026-12-01",
            "total_amount": "1.00",
            "lines": [
                {
                    "description": "Beam",
                    "quantity": "1",
                    "unit_price": "1.00",
                    "unit_of_measure": "ea",
                    "line_total": "1.00",
                    "material_id": str(uuid.uuid4()),
                }
            ],
        },
    )
    assert r.status_code in (404, 422), r.text


def test_budget_amount_overflow_is_422(api: TestClient, world: World) -> None:
    as_user(api, world.owner)
    r = api.post(
        f"{API}/projects/{world.project.id}/budget-revisions",
        json={
            "cost_code_id": world.cost_code_id,
            "budget_amount": "99999999999999999999",
            "effective_date": "2026-01-01",
        },
    )
    assert r.status_code == 422, r.text


@pytest.mark.parametrize(
    "path", ["/projects", "/vendors", "/materials", "/cost-codes", "/purchase-orders", "/invoices"]
)
def test_nul_byte_in_query_is_422(api: TestClient, world: World, path: str) -> None:
    as_user(api, world.owner)
    r = api.get(f"{API}{path}?q=%00")
    assert r.status_code == 422, r.text
    assert r.headers["x-request-id"]


def test_huge_offset_is_422(api: TestClient, world: World) -> None:
    as_user(api, world.owner)
    r = api.get(f"{API}/invoices", params={"offset": "99999999999999999999"})
    assert r.status_code == 422
    assert api.get(f"{API}/invoices", params={"offset": "1000000"}).status_code == 200


def test_nul_byte_in_json_is_422(api: TestClient) -> None:
    r = api.post(f"{API}/auth/login", json={"email": "a\u0000b@c.d", "password": "x"})
    assert r.status_code == 422
    # A literal backslash followed by "u0000" is ordinary text, not a NUL.
    r = api.post(f"{API}/auth/login", json={"email": "a\\u0000b@c.d", "password": "x"})
    assert r.status_code == 401


def test_json_body_size_limit(api: TestClient) -> None:
    big = {"email": "x" * (MAX_JSON_BODY_BYTES + 10), "password": "x"}
    r = api.post(f"{API}/auth/login", json=big)
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "payload_too_large"


@pytest.mark.parametrize("value", ["abc", "NaN", [1], "xyz", "1e999999"])
def test_policy_amount_conditions_never_500(api: TestClient, world: World, value: Any) -> None:
    as_user(api, world.owner)
    r = api.post(
        f"{API}/approval-policies",
        json={
            "name": "x x x",
            "document_type": "purchase_order",
            "priority": 100,
            "conditions": {"min_amount": value},
            "steps": [{"step": 1, "any_of_roles": ["owner"]}],
            "due_hours": 48,
        },
    )
    assert r.status_code == 422, r.text


def test_requisition_zero_quantity_is_not_500(api: TestClient, world: World) -> None:
    as_user(api, world.site)
    r = api.post(
        f"{API}/requisitions",
        json={
            "project_id": str(world.project.id),
            "lines": [{"description": "Beam", "quantity": "0", "unit_of_measure": "ea"}],
        },
    )
    assert r.status_code in (201, 422), r.text
    r = api.post(
        f"{API}/requisitions",
        json={
            "project_id": str(world.project.id),
            "lines": [{"description": "Beam", "quantity": "9" * 30, "unit_of_measure": "ea"}],
        },
    )
    assert r.status_code == 422, r.text


# --- SEC-11, SEC-13, SEC-14 -----------------------------------------------------------------------


def test_sec11_organization_creation_is_capped(
    api: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import get_settings

    monkeypatch.setenv("MAX_OWNED_ORGANIZATIONS", "2")
    get_settings.cache_clear()
    login(api, make_user(db))
    codes = [
        api.post(f"{API}/organizations", json={"name": f"Self Org {i}"}).status_code
        for i in range(3)
    ]
    assert codes == [201, 201, 422]


def test_sec11_signup_defaults_off_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import Settings

    monkeypatch.setenv("AUTH_SECRET_KEY", "x" * 48)
    assert Settings(app_env="development").organization_signup_enabled
    assert not Settings(app_env="production").organization_signup_enabled
    assert Settings(
        app_env="production", allow_organization_signup=True
    ).organization_signup_enabled


def test_sec13_change_password_rules_and_throttle(
    api: TestClient, db: Session, org: Organization
) -> None:
    user = make_member(db, org, Role.AUDITOR)
    login(api, user)
    url = f"{API}/auth/change-password"
    same = api.post(url, json={"current_password": PASSWORD, "new_password": PASSWORD})
    assert same.status_code == 422
    weak = api.post(url, json={"current_password": PASSWORD, "new_password": "aaaaaaaaaaaa"})
    assert weak.status_code == 422
    codes = [
        api.post(url, json={"current_password": "nope", "new_password": "x" * 12}).status_code
        for _ in range(4)
    ]
    assert codes[-1] == 429


def test_sec14_failed_login_is_visible_to_each_tenant(
    api: TestClient, db: Session, org: Organization
) -> None:
    second = make_org(db, "Second Tenant")
    user = make_member(db, org, Role.AUDITOR)
    add_member(db, second, user, Role.AUDITOR)
    r = api.post(f"{API}/auth/login", json={"email": user.email, "password": "wrong-pass"})
    assert r.status_code == 401
    rows = db.scalars(
        select(AuditLog).where(
            AuditLog.action == "auth.login_failed", AuditLog.entity_id == user.id
        )
    ).all()
    assert {r.organization_id for r in rows} == {org.id, second.id}
    login(api, user)
    audit = api.get(f"{API}/audit-logs", params={"action": "auth.login_failed"})
    assert audit.status_code == 200
    assert audit.json()["total"] >= 1


def test_sec19_control_setting_changes_notify_owners_and_controllers(
    api: TestClient, db: Session, org: Organization
) -> None:
    owner = make_member(db, org, Role.OWNER)
    controller = make_member(db, org, Role.FINANCE_CONTROLLER)
    admin = make_member(db, org, Role.ADMIN)
    login(api, admin)
    view = api.get(f"{API}/organizations/current/settings").json()
    body = {**view["settings"], "reason": "Supplier price volatility"}
    body["matching"] = {**body["matching"], "price_tolerance_pct": "50"}
    assert api.put(f"{API}/organizations/current/settings", json=body).status_code == 200
    for user in (owner, controller):
        note = db.scalars(
            select(Notification).where(
                Notification.user_id == user.id, Notification.kind == "control_settings_changed"
            )
        ).one()
        assert "price_tolerance_pct: 2 -> 50" in note.body
