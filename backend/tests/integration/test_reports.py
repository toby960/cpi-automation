"""Phase 9: reports reconcile with the underlying records, respect scope, and say when there
is not enough data (CLAUDE.md §13 Phase 9 acceptance)."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.invoices.models import Invoice
from app.modules.organizations.models import Organization
from app.modules.projects.models import ProjectBudget
from app.modules.purchase_orders.models import PurchaseOrder
from app.modules.vendors.models import Vendor
from tests.factories import login, make_member, make_org, make_project
from tests.integration.test_approvals import clean_invoice, decide
from tests.po_helpers import World, as_user, receive, sent_po

pytestmark = pytest.mark.db
API = "/api/v1"


def budget(db: Session, w: World, amount: str, version: int = 1) -> None:
    db.add(
        ProjectBudget(
            organization_id=w.project.organization_id,
            project_id=w.project.id,
            cost_code_id=w.cost_code_id,
            budget_amount=D(amount),
            currency="USD",
            effective_date=date(2026, 1, 1),
            version=version,
        )
    )
    db.flush()


def get(api: TestClient, path: str, expect: int = 200) -> Any:
    r = api.get(f"{API}{path}")
    assert r.status_code == expect, r.text
    return r.json()


def approved_and_pending(
    api: TestClient, w: World, db: Session
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two POs on the project: one with an approved $1,200 invoice, one with a pending $600 one."""
    approved, _ap = clean_invoice(api, w, db, qty="10")
    as_user(api, w.pm)
    decide(api, approved)
    pending, _ = clean_invoice(api, w, db, qty="5")
    return approved, pending


def test_project_spend_reconciles_with_pos_and_invoices(
    api: TestClient, world: World, db: Session
) -> None:
    budget(db, world, "1000.00")
    budget(db, world, "5000.00", version=2)  # only the latest version counts
    approved_and_pending(api, world, db)
    as_user(api, world.controller)
    rep = get(api, "/reports/project-spend")
    line = next(ln for ln in rep["lines"] if ln["cost_code_id"] == world.cost_code_id)
    committed = db.scalar(
        select(func.sum(PurchaseOrder.total_amount)).where(
            PurchaseOrder.organization_id == world.project.organization_id
        )
    )
    assert D(line["budget"]) == D("5000.00")
    assert D(line["committed"]) == committed == D("1800.00")
    assert D(line["invoiced_approved"]) == D("1200.00")
    assert D(line["invoiced_pending"]) == D("600.00")
    assert D(line["exposure"]) == D("1800.00") and D(line["remaining"]) == D("3200.00")
    assert line["percent_used"] == "36.0" and line["over_budget"] is False
    total = rep["projects"][0]
    assert D(total["invoiced_approved"]) + D(total["invoiced_pending"]) == db.scalar(
        select(func.sum(Invoice.total_amount)).where(
            Invoice.organization_id == world.project.organization_id
        )
    )
    assert "committed" in rep["definitions"]


def test_ap_aging_buckets_and_totals_match_invoices(
    api: TestClient, world: World, db: Session
) -> None:
    approved, _pending = approved_and_pending(api, world, db)
    inv = db.get_one(Invoice, approved["id"])
    inv.due_date = date(2026, 10, 1)
    db.flush()
    as_user(api, world.controller)
    rep = get(api, "/reports/ap-aging?as_of=2026-12-03")
    assert D(rep["totals"]["buckets"]["days_61_90"]) == D("1200.00")  # 63 days past due
    assert D(rep["totals"]["approved_total"]) == D("1200.00")
    assert D(rep["totals"]["in_process_total"]) == D("600.00")
    assert rep["totals"]["invoice_count"] == 1
    assert "Payments are not tracked" in rep["note"]
    rep = get(api, "/reports/ap-aging?as_of=2026-10-01")
    assert D(rep["totals"]["buckets"]["current"]) == D("1200.00")
    # The dashboard shows the same totals.
    dash = get(api, "/reports/dashboard")
    assert D(dash["ap_in_process"]) == D("600.00")
    assert dash["invoices"]["awaiting_approval"] == 1


def test_po_fulfillment_partial_and_overdue(api: TestClient, world: World, db: Session) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "40")
    receive(api, po, "35")
    row = db.get_one(PurchaseOrder, po["id"])
    row.expected_delivery_date = datetime.now(UTC).date() - timedelta(days=3)
    db.flush()
    as_user(api, world.procurement)
    rep = get(api, "/reports/po-fulfillment")
    r = next(x for x in rep if x["po_number"] == po["po_number"])
    assert D(r["quantity_accepted"]) == 75 and D(r["quantity_remaining"]) == 25
    assert r["percent_received"] == "75.0" and r["deliveries"] == 2
    assert D(r["received_value"]) == D("9000.00")
    assert r["overdue"] is True and rep[0]["po_number"] == po["po_number"]  # overdue first
    dash = get(api, "/reports/dashboard")
    assert dash["purchasing"]["overdue_deliveries"] == 1
    assert dash["purchasing"]["partially_received"] == 1


def test_vendor_performance_needs_enough_data(api: TestClient, world: World, db: Session) -> None:
    po = sent_po(api, world, qty="300")
    as_user(api, world.site)
    receive(api, po, "100")
    receive(api, po, "90", delivered="100", line={"quantity_damaged": "10"})
    as_user(api, world.controller)
    v = next(x for x in get(api, "/reports/vendor-performance") if x["vendor_code"] == "V-STEEL")
    assert v["deliveries"] == 2 and v["sufficient_data"] is False
    assert v["on_time"]["percent"] is None and v["damage_reject_percent"] is None
    as_user(api, world.site)
    receive(api, po, "100")
    as_user(api, world.controller)
    v = next(x for x in get(api, "/reports/vendor-performance") if x["vendor_code"] == "V-STEEL")
    assert v["sufficient_data"] is True
    assert v["damage_reject_percent"] == "3.3"  # 10 of 300 delivered
    assert v["on_time"]["sufficient_data"] is False  # PO had no expected date: not evaluable


def test_processing_performance_reports_insufficient_data(
    api: TestClient, world: World, db: Session
) -> None:
    approved_and_pending(api, world, db)
    as_user(api, world.controller)
    p = get(api, "/reports/processing-performance?days=30")
    assert p["invoices_received"] == 2
    assert p["exception_rate"]["denominator"] == 2
    assert (
        p["exception_rate"]["percent"] is None and p["exception_rate"]["sufficient_data"] is False
    )
    assert (
        p["receipt_to_approval"]["count"] == 1
        and p["receipt_to_approval"]["median_hours"] is not None
    )
    assert p["approvals_pending_by_age"]["under_1_day"] == 1
    assert sum(w["invoices_received"] for w in p["throughput"]) == 2
    assert "tokens only" in p["note"]
    assert get(api, "/reports/processing-performance?days=1", 422)


def test_scope_and_permissions(api: TestClient, world: World, db: Session) -> None:
    org = db.get_one(Organization, world.project.organization_id)
    other = make_project(db, org, "OTHER")
    budget(db, world, "1000.00")
    db.add(
        ProjectBudget(
            organization_id=org.id,
            project_id=other.id,
            cost_code_id=world.cost_code_id,
            budget_amount=D("777.00"),
            currency="USD",
            effective_date=date(2026, 1, 1),
            version=1,
        )
    )
    db.flush()
    as_user(api, world.pm)  # manages world.project only
    rep = get(api, "/reports/project-spend")
    assert {p["project_code"] for p in rep["projects"]} == {world.project.project_code}
    assert get(api, f"/reports/project-spend?project_id={other.id}")["projects"] == []
    get(api, "/reports/processing-performance", 403)
    get(api, "/reports/vendor-performance", 403)
    dash = get(api, "/reports/dashboard")
    assert dash["automation"] is None and dash["recent_activity"] is None
    assert [p["project_code"] for p in dash["project_spend"]] == [world.project.project_code]

    as_user(api, world.site)
    get(api, "/reports/project-spend", 403)
    get(api, "/reports/ap-aging.csv", 403)
    dash = get(api, "/reports/dashboard")
    assert dash["invoices"] is None and dash["ap_aging"] is None and dash["project_spend"] is None

    as_user(api, world.owner)
    dash = get(api, "/reports/dashboard")
    assert dash["is_demo"] is False and dash["recent_activity"] and dash["automation"]


def test_other_tenant_cannot_read_reports_by_id(api: TestClient, world: World, db: Session) -> None:
    budget(db, world, "1000.00")
    stranger = make_member(db, make_org(db, "Other org"), Role.OWNER)
    login(api, stranger)
    rep = get(api, f"/reports/project-spend?project_id={world.project.id}")
    assert rep == {"projects": [], "lines": [], "definitions": rep["definitions"]}
    assert get(api, "/reports/ap-aging")["rows"] == []
    assert get(api, "/reports/po-fulfillment") == []


def test_csv_exports_are_safe_and_audited(api: TestClient, world: World, db: Session) -> None:
    approved_and_pending(api, world, db)
    vendor = db.get_one(Vendor, world.vendor_id)
    vendor.display_name = "=cmd|'/c calc'!A1"
    db.flush()
    as_user(api, world.controller)
    for name in (
        "ap-aging",
        "project-spend",
        "po-fulfillment",
        "vendor-performance",
        "processing-performance",
    ):
        r = api.get(f"{API}/reports/{name}.csv")
        assert r.status_code == 200, (name, r.text)
        assert r.headers["content-type"].startswith("text/csv")
        assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(api.get(f"{API}/reports/ap-aging.csv").text)))
    assert rows[0]["vendor"].startswith("'=")
    assert rows[-1]["vendor"] == "Total"
    assert (
        db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "report.exported")) == 6
    )


def test_operations_view(api: TestClient, world: World, db: Session) -> None:
    from app.workers.models import Job, JobStatus

    approved_and_pending(api, world, db)  # queues notification emails
    job = db.scalars(select(Job)).first()
    assert job is not None
    job.status, job.last_error_safe = JobStatus.FAILED, "Email provider rejected the address"
    db.flush()
    as_user(api, world.controller)
    ops = get(api, "/reports/operations")
    assert ops["jobs_by_status"]["notification.email"]["failed"] == 1
    assert ops["recent_failures"][0]["last_error_safe"] == "Email provider rejected the address"
    assert ops["oldest_queued_minutes"] is not None  # no worker ran in this test
    as_user(api, world.pm)
    get(api, "/reports/operations", 403)
