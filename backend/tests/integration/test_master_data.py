from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.cost_codes.models import CostCode
from app.modules.organizations.models import Organization
from app.modules.projects.models import ProjectBudget
from app.modules.users.models import User
from tests.factories import login, make_member, make_org

pytestmark = pytest.mark.db

API = "/api/v1"


@pytest.fixture
def org(db: Session) -> Organization:
    return make_org(db, "ABC (test)")


@pytest.fixture
def admin(db: Session, org: Organization) -> User:
    return make_member(db, org, Role.ADMIN, full_name="Ada Admin")


@pytest.fixture
def as_admin(api: TestClient, admin: User) -> TestClient:
    return login(api, admin)


def create(client: TestClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post(f"{API}{path}", json=body)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


VENDOR = {
    "vendor_code": "V-STEEL",
    "legal_name": "ABC Steel Supply LLC",
    "display_name": "ABC Steel Supply",
    "payment_terms": "Net 30",
}


# --- Vendors ---------------------------------------------------------------------------------


def test_vendor_crud_with_audit(as_admin: TestClient, db: Session) -> None:
    vendor = create(as_admin, "/vendors", VENDOR)
    assert vendor["status"] == "pending" and vendor["version"] == 1

    updated = as_admin.patch(
        f"{API}/vendors/{vendor['id']}",
        json={"version": 1, "status": "active", "approved_vendor": True},
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2

    got = as_admin.get(f"{API}/vendors/{vendor['id']}").json()
    assert got["status"] == "active" and got["approved_vendor"] is True

    actions = db.scalars(
        select(AuditLog.action)
        .where(AuditLog.entity_id == vendor["id"])
        .order_by(AuditLog.created_at)
    ).all()
    assert actions == ["vendor.created", "vendor.status_changed"]
    change = db.scalars(select(AuditLog).where(AuditLog.action == "vendor.status_changed")).one()
    assert change.before_json == {"status": "pending", "approved_vendor": False}
    assert change.after_json == {"status": "active", "approved_vendor": True}


def test_stale_version_is_rejected(as_admin: TestClient) -> None:
    vendor = create(as_admin, "/vendors", VENDOR)
    first = as_admin.patch(
        f"{API}/vendors/{vendor['id']}", json={"version": 1, "contact_name": "A"}
    )
    stale = as_admin.patch(
        f"{API}/vendors/{vendor['id']}", json={"version": 1, "contact_name": "B"}
    )
    assert first.status_code == 200
    assert stale.status_code == 409
    assert stale.json()["error"]["details"]["current_version"] == 2


def test_noop_patch_does_not_bump_version_or_audit(as_admin: TestClient, db: Session) -> None:
    vendor = create(as_admin, "/vendors", VENDOR)
    response = as_admin.patch(
        f"{API}/vendors/{vendor['id']}", json={"version": 1, "display_name": "ABC Steel Supply"}
    )
    assert response.json()["version"] == 1
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "vendor.updated")) is None


@pytest.mark.parametrize("code", ["V-STEEL", "v-steel"])
def test_duplicate_vendor_code_conflicts_case_insensitively(
    as_admin: TestClient, code: str
) -> None:
    create(as_admin, "/vendors", VENDOR)
    response = as_admin.post(f"{API}/vendors", json={**VENDOR, "vendor_code": code})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


def test_same_code_allowed_in_another_org(
    api: TestClient, db: Session, as_admin: TestClient
) -> None:
    create(as_admin, "/vendors", VENDOR)
    other_admin = make_member(db, make_org(db, "Other"), Role.ADMIN)
    api.post(f"{API}/auth/logout")
    login(api, other_admin)
    create(api, "/vendors", VENDOR)


def test_required_fields_cannot_be_cleared(as_admin: TestClient) -> None:
    vendor = create(as_admin, "/vendors", VENDOR)
    response = as_admin.patch(
        f"{API}/vendors/{vendor['id']}", json={"version": 1, "display_name": None}
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "extra",
    [{"organization_id": "00000000-0000-0000-0000-000000000001"}, {"id": "x"}, {"version": 9}],
)
def test_unknown_or_protected_fields_rejected(as_admin: TestClient, extra: dict[str, Any]) -> None:
    response = as_admin.post(f"{API}/vendors", json={**VENDOR, **extra})
    assert response.status_code == 422


def test_invalid_vendor_email_rejected(as_admin: TestClient) -> None:
    response = as_admin.post(f"{API}/vendors", json={**VENDOR, "contact_email": "not-an-email"})
    assert response.status_code == 422


def test_vendor_list_filters_search_and_sort(as_admin: TestClient) -> None:
    create(as_admin, "/vendors", VENDOR)
    create(
        as_admin,
        "/vendors",
        {
            **VENDOR,
            "vendor_code": "V-LUM",
            "display_name": "Northstar Lumber",
            "legal_name": "Northstar Lumber Inc",
            "status": "active",
        },
    )
    create(
        as_admin,
        "/vendors",
        {
            **VENDOR,
            "vendor_code": "V-PCT",
            "display_name": "100% Percent Co",
            "legal_name": "Percent Co LLC",
        },
    )

    names = lambda r: [v["display_name"] for v in r.json()["items"]]  # noqa: E731
    assert names(as_admin.get(f"{API}/vendors?q=lumber")) == ["Northstar Lumber"]
    assert names(as_admin.get(f"{API}/vendors?status=active")) == ["Northstar Lumber"]
    # LIKE wildcards in user input are matched literally.
    assert names(as_admin.get(f"{API}/vendors", params={"q": "%"})) == ["100% Percent Co"]
    assert names(as_admin.get(f"{API}/vendors?sort=-display_name")) == [
        "Northstar Lumber",
        "ABC Steel Supply",
        "100% Percent Co",
    ]
    assert as_admin.get(f"{API}/vendors?sort=legal_name").status_code == 422


# --- Role enforcement --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "path", "body", "expected"),
    [
        (Role.AP_SPECIALIST, "/vendors", VENDOR, 403),
        (Role.PROCUREMENT_MANAGER, "/vendors", VENDOR, 201),
        (Role.AUDITOR, "/vendors", VENDOR, 403),
        (
            Role.PROCUREMENT_MANAGER,
            "/materials",
            {"sku_or_code": "M-1", "name": "Rebar #4", "default_unit": "ea"},
            201,
        ),
        (
            Role.FINANCE_CONTROLLER,
            "/materials",
            {"sku_or_code": "M-1", "name": "Rebar #4", "default_unit": "ea"},
            403,
        ),
        (
            Role.FINANCE_CONTROLLER,
            "/cost-codes",
            {"code": "05-120", "name": "Structural steel"},
            201,
        ),
        (Role.PROJECT_MANAGER, "/cost-codes", {"code": "05-120", "name": "Structural steel"}, 403),
        (Role.PROJECT_MANAGER, "/projects", {"project_code": "P-1", "name": "X"}, 403),
    ],
)
def test_manage_permissions(
    api: TestClient,
    db: Session,
    org: Organization,
    role: Role,
    path: str,
    body: dict[str, Any],
    expected: int,
) -> None:
    login(api, make_member(db, org, role))
    assert api.post(f"{API}{path}", json=body).status_code == expected


def test_site_supervisor_cannot_read_vendors(
    api: TestClient, db: Session, org: Organization
) -> None:
    login(api, make_member(db, org, Role.SITE_SUPERVISOR))
    assert api.get(f"{API}/vendors").status_code == 403


# --- Projects, assignments and project-scoped access --------------------------------------------


def test_project_scoped_roles_only_see_assigned_projects(
    api: TestClient, db: Session, org: Organization, as_admin: TestClient
) -> None:
    pm = make_member(db, org, Role.PROJECT_MANAGER, full_name="Morgan PM")
    site = make_member(db, org, Role.SITE_SUPERVISOR, full_name="Sam Site")
    downtown = create(
        as_admin,
        "/projects",
        {
            "project_code": "DOB",
            "name": "Downtown Office",
            "project_manager_user_id": str(pm.id),
            "status": "active",
        },
    )
    westside = create(
        as_admin,
        "/projects",
        {"project_code": "WMC", "name": "Westside Medical", "status": "active"},
    )
    assigned = as_admin.post(
        f"{API}/projects/{westside['id']}/members", json={"user_id": str(site.id)}
    )
    assert assigned.status_code == 201
    assert [m["full_name"] for m in assigned.json()] == ["Sam Site"]
    as_admin.post(f"{API}/auth/logout")

    login(api, pm)
    assert [p["project_code"] for p in api.get(f"{API}/projects").json()["items"]] == ["DOB"]
    assert api.get(f"{API}/projects/{westside['id']}").status_code == 404
    assert (
        api.get(f"{API}/projects/{downtown['id']}").json()["project_manager"]["full_name"]
        == "Morgan PM"
    )
    assert api.get(f"{API}/reports/dashboard").json()["total_projects"] == 1
    api.post(f"{API}/auth/logout")

    login(api, site)
    assert [p["project_code"] for p in api.get(f"{API}/projects").json()["items"]] == ["WMC"]
    assert api.get(f"{API}/projects/{downtown['id']}").status_code == 404
    dashboard = api.get(f"{API}/reports/dashboard").json()
    assert dashboard["total_projects"] == 1
    assert dashboard["active_vendors"] is None  # no vendors:read, so hidden, not zero


def test_project_manager_must_be_member_of_org(as_admin: TestClient, db: Session) -> None:
    outsider = make_member(db, make_org(db, "Elsewhere"), Role.PROJECT_MANAGER)
    response = as_admin.post(
        f"{API}/projects",
        json={"project_code": "X", "name": "X", "project_manager_user_id": str(outsider.id)},
    )
    assert response.status_code == 404


def test_project_dates_validated(as_admin: TestClient) -> None:
    bad = {"project_code": "D", "name": "D", "start_date": "2026-06-01", "end_date": "2026-01-01"}
    assert as_admin.post(f"{API}/projects", json=bad).status_code == 422
    project = create(
        as_admin, "/projects", {"project_code": "D", "name": "D", "start_date": "2026-06-01"}
    )
    patch = as_admin.patch(
        f"{API}/projects/{project['id']}", json={"version": 1, "end_date": "2026-01-01"}
    )
    assert patch.status_code == 422


def test_duplicate_assignment_conflicts_and_unassign_works(
    as_admin: TestClient, db: Session, org: Organization
) -> None:
    site = make_member(db, org, Role.SITE_SUPERVISOR)
    project = create(as_admin, "/projects", {"project_code": "P", "name": "P"})
    url = f"{API}/projects/{project['id']}/members"
    assert as_admin.post(url, json={"user_id": str(site.id)}).status_code == 201
    assert as_admin.post(url, json={"user_id": str(site.id)}).status_code == 409
    assert as_admin.delete(f"{url}/{site.id}").status_code == 204
    assert as_admin.get(url).json() == []
    assert as_admin.delete(f"{url}/{site.id}").status_code == 404


# --- Budgets -------------------------------------------------------------------------------


def test_budget_revisions_are_versioned_and_audited(as_admin: TestClient, db: Session) -> None:
    project = create(as_admin, "/projects", {"project_code": "DOB", "name": "Downtown"})
    steel = create(as_admin, "/cost-codes", {"code": "05-120", "name": "Structural steel"})
    concrete = create(as_admin, "/cost-codes", {"code": "03-300", "name": "Concrete"})
    url = f"{API}/projects/{project['id']}/budget-revisions"

    v1 = create(
        as_admin,
        url.removeprefix(API),
        {"cost_code_id": steel["id"], "budget_amount": "150000", "effective_date": "2026-01-01"},
    )
    assert v1["version"] == 1 and v1["budget_amount"] == "150000.00"

    no_reason = as_admin.post(
        url,
        json={
            "cost_code_id": steel["id"],
            "budget_amount": "175000.00",
            "effective_date": "2026-03-01",
        },
    )
    assert no_reason.status_code == 422
    assert no_reason.json()["error"]["code"] == "business_rule_violation"

    v2 = create(
        as_admin,
        url.removeprefix(API),
        {
            "cost_code_id": steel["id"],
            "budget_amount": "175000.00",
            "effective_date": "2026-03-01",
            "reason": "Change order CO-004 (fictional)",
        },
    )
    assert v2["version"] == 2
    create(
        as_admin,
        url.removeprefix(API),
        {
            "cost_code_id": concrete["id"],
            "budget_amount": "80000.50",
            "effective_date": "2026-01-01",
        },
    )

    budget = as_admin.get(f"{API}/projects/{project['id']}/budget").json()
    assert budget["total_budget"] == "255000.50"
    assert [(ln["cost_code"], ln["version"]) for ln in budget["lines"]] == [
        ("03-300", 1),
        ("05-120", 2),
    ]

    history = as_admin.get(
        f"{API}/projects/{project['id']}/budget/history", params={"cost_code_id": steel["id"]}
    ).json()
    assert [(h["version"], h["budget_amount"]) for h in history] == [
        (2, "175000.00"),
        (1, "150000.00"),
    ]

    audit = db.scalars(select(AuditLog).where(AuditLog.action == "project.budget_revised")).all()
    assert len(audit) == 3
    assert any(a.reason == "Change order CO-004 (fictional)" for a in audit)


@pytest.mark.parametrize("amount", [150000.5, "-1", "abc"])
def test_budget_amount_validation(as_admin: TestClient, amount: object) -> None:
    project = create(as_admin, "/projects", {"project_code": "P", "name": "P"})
    cc = create(as_admin, "/cost-codes", {"code": "01", "name": "General"})
    response = as_admin.post(
        f"{API}/projects/{project['id']}/budget-revisions",
        json={"cost_code_id": cc["id"], "budget_amount": amount, "effective_date": "2026-01-01"},
    )
    assert response.status_code == 422


def test_inactive_cost_code_cannot_be_budgeted(as_admin: TestClient) -> None:
    project = create(as_admin, "/projects", {"project_code": "P", "name": "P"})
    cc = create(as_admin, "/cost-codes", {"code": "01", "name": "General", "active": False})
    response = as_admin.post(
        f"{API}/projects/{project['id']}/budget-revisions",
        json={"cost_code_id": cc["id"], "budget_amount": "1", "effective_date": "2026-01-01"},
    )
    assert response.status_code == 422


def test_budget_history_cannot_be_overwritten(as_admin: TestClient, db: Session) -> None:
    project = create(as_admin, "/projects", {"project_code": "P", "name": "P"})
    cc = create(as_admin, "/cost-codes", {"code": "01", "name": "General"})
    create(
        as_admin,
        f"/projects/{project['id']}/budget-revisions",
        {"cost_code_id": cc["id"], "budget_amount": "10", "effective_date": "2026-01-01"},
    )
    for statement in (
        "UPDATE project_budgets SET budget_amount = 0",
        "DELETE FROM project_budgets",
    ):
        with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
            db.execute(text(statement))


def test_database_rejects_cross_tenant_budget_reference(
    db: Session, org: Organization, as_admin: TestClient
) -> None:
    """Composite tenant FK (D-10): even a buggy code path cannot link two orgs' records."""
    project = create(as_admin, "/projects", {"project_code": "P", "name": "P"})
    foreign_cc = CostCode(organization_id=make_org(db, "Foreign").id, code="X", name="Foreign")
    db.add(foreign_cc)
    db.flush()
    with pytest.raises(IntegrityError, match="fk_project_budgets_org_cost_code"), db.begin_nested():
        db.add(
            ProjectBudget(
                organization_id=org.id,
                project_id=project["id"],
                cost_code_id=foreign_cc.id,
                budget_amount=Decimal("1"),
                currency="USD",
                effective_date=date(2026, 1, 1),
                version=1,
            )
        )
        db.flush()


MASTER_KEYS = (
    "active_projects",
    "total_projects",
    "active_vendors",
    "approved_vendors",
    "active_materials",
    "active_cost_codes",
)


def test_dashboard_counts_match_database(as_admin: TestClient) -> None:
    create(as_admin, "/projects", {"project_code": "A", "name": "A", "status": "active"})
    create(as_admin, "/projects", {"project_code": "B", "name": "B"})
    create(as_admin, "/vendors", {**VENDOR, "status": "active", "approved_vendor": True})
    create(as_admin, "/vendors", {**VENDOR, "vendor_code": "V2", "status": "suspended"})
    create(as_admin, "/materials", {"sku_or_code": "M1", "name": "Beam", "default_unit": "ea"})
    create(as_admin, "/cost-codes", {"code": "01", "name": "General"})
    dash = as_admin.get(f"{API}/reports/dashboard").json()
    assert {k: dash[k] for k in MASTER_KEYS} == {
        "active_projects": 1,
        "total_projects": 2,
        "active_vendors": 1,
        "approved_vendors": 1,
        "active_materials": 1,
        "active_cost_codes": 1,
    }
    # Phase 9 sections are present and empty for a new organization, not fabricated.
    assert dash["invoices"]["received_this_month"] == 0
    assert dash["ap_aging"]["current"] == "0.00"
    assert dash["project_spend"] == []  # no budget and no spend yet: nothing to show
    assert dash["automation"]["exception_rate"]["percent"] is None
