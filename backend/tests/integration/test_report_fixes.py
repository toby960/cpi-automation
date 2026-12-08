"""QA fixes for reports, CSV and audit (the QA_APPROVALS_ACCOUNTING_REPORTS QA review, REP-*)."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog
from app.modules.invoices.models import Invoice
from app.modules.organizations.models import Organization
from app.modules.purchase_orders.models import PurchaseOrder
from app.modules.receiving.models import DeliveryRecord
from tests.integration.test_approvals import clean_invoice
from tests.po_helpers import World, as_user, post, receive, sent_po

pytestmark = pytest.mark.db
API = "/api/v1"
CHICAGO = ZoneInfo("America/Chicago")


def get(api: TestClient, path: str) -> Any:
    r = api.get(f"{API}{path}")
    assert r.status_code == 200, r.text
    return r.json()


def org_of(db: Session, w: World) -> Organization:
    return db.get_one(Organization, w.project.organization_id)


def test_vendor_on_time_uses_organization_date(api: TestClient, world: World, db: Session) -> None:
    """REP-01: received 8 pm Chicago on the due date (02:00 UTC next day) is on time."""
    org_of(db, world).timezone = "America/Chicago"
    po = sent_po(api, world, qty="30")
    as_user(api, world.site)
    for _ in range(3):
        receive(api, po, "10")
    due = date(2026, 12, 1)
    db.get_one(PurchaseOrder, uuid.UUID(po["id"])).expected_delivery_date = due
    for d in db.scalars(
        select(DeliveryRecord).where(DeliveryRecord.purchase_order_id == uuid.UUID(po["id"]))
    ):
        d.received_at = datetime(2026, 12, 1, 20, 0, tzinfo=CHICAGO).astimezone(UTC)
    db.flush()
    as_user(api, world.controller)
    v = next(x for x in get(api, "/reports/vendor-performance") if x["vendor_code"] == "V-STEEL")
    assert v["on_time"]["numerator"] == 3 and v["on_time"]["denominator"] == 3


def test_po_fulfillment_does_not_add_different_units(
    api: TestClient, world: World, db: Session
) -> None:
    """REP-02: 1000 each at 1.00 + 1 lot at 10,000; only the lot received -> ~90.9 % by value."""
    as_user(api, world.procurement)
    body = {
        "project_id": str(world.project.id),
        "vendor_id": world.vendor_id,
        "lines": [
            {
                "description": "Anchor bolts (fictional)",
                "quantity_ordered": "1000",
                "unit_of_measure": "ea",
                "unit_price": "1.00",
                "cost_code_id": world.cost_code_id,
            },
            {
                "description": "Rebar package (fictional)",
                "quantity_ordered": "1",
                "unit_of_measure": "lot",
                "unit_price": "10000.00",
                "cost_code_id": world.cost_code_id,
            },
        ],
    }
    po = post(api, "/purchase-orders", body, 201)
    po = post(api, f"/purchase-orders/{po['id']}/submit", {"version": po["version"]})
    for user in (world.pm, world.controller):
        as_user(api, user)
        po = post(api, f"/purchase-orders/{po['id']}/approve", {"version": po["version"]})
    as_user(api, world.procurement)
    po = post(api, f"/purchase-orders/{po['id']}/send", {"version": po["version"]})
    lot = next(ln for ln in po["lines"] if ln["unit_of_measure"] == "lot")
    as_user(api, world.site)
    r = api.post(
        f"{API}/deliveries",
        json={
            "purchase_order_id": po["id"],
            "lines": [
                {
                    "purchase_order_line_id": lot["id"],
                    "quantity_delivered": "1",
                    "quantity_accepted": "1",
                }
            ],
        },
    )
    assert r.status_code == 201, r.text
    as_user(api, world.procurement)
    row = next(x for x in get(api, "/reports/po-fulfillment") if x["po_number"] == po["po_number"])
    assert row["percent_received"] == "90.9"
    assert row["mixed_units"] is True and row["unit_of_measure"] is None
    assert row["quantity_open"] is None and row["quantity_remaining"] is None
    assert D(row["received_value"]) == D("10000.00")
    text = api.get(f"{API}/reports/po-fulfillment.csv").text
    csv_row = next(
        x for x in csv.DictReader(io.StringIO(text)) if x["po_number"] == po["po_number"]
    )
    assert csv_row["percent_received"] == "90.9" and csv_row["quantity_open"] == ""


def test_po_fulfillment_single_unit_and_invoiced_split(
    api: TestClient, world: World, db: Session
) -> None:
    """REP-04: approved vs pending invoiced amounts are separate; quantities normalized."""
    inv, _ = clean_invoice(api, world, db, qty="10")  # pending approval, fully received
    as_user(api, world.procurement)
    rows = get(api, "/reports/po-fulfillment?open_only=false")
    row = next(x for x in rows if x["purchase_order_id"] == inv["purchase_order_id"])
    assert row["invoiced_amount"] == "0.00" and row["invoiced_pending_amount"] == "1200.00"
    assert row["unit_of_measure"] == "ea" and row["quantity_open"] == "10.0000"
    assert row["percent_received"] == "100.0"


def test_project_spend_csv_keeps_negative_numbers_numeric(
    api: TestClient, world: World, db: Session
) -> None:
    """REP-03: remaining = -1200.00 (spend without budget) stays a number."""
    clean_invoice(api, world, db, qty="10")
    as_user(api, world.controller)
    text = api.get(f"{API}/reports/project-spend.csv").text
    rows = list(csv.DictReader(io.StringIO(text)))
    negatives = [v for r in rows for v in r.values() if v and v.lstrip("'").startswith("-")]
    assert negatives and all(not v.startswith("'") for v in negatives)


def test_weekly_throughput_uses_organization_week(
    api: TestClient, world: World, db: Session
) -> None:
    """REP-05: Sunday 19:30 Chicago is Monday 01:30 UTC; it belongs to the Sunday's week."""
    org_of(db, world).timezone = "America/Chicago"
    inv, _ = clean_invoice(api, world, db, qty="10")
    sunday = datetime(2026, 11, 29, 19, 30, tzinfo=CHICAGO)
    db.get_one(Invoice, uuid.UUID(inv["id"])).received_at = sunday.astimezone(UTC)
    db.flush()
    as_user(api, world.controller)
    perf = get(api, "/reports/processing-performance")
    weeks = {w["week"]: w for w in perf["throughput"]}
    assert weeks["2026-W48"]["invoices_received"] == 1
    assert "2026-W49" not in weeks or weeks["2026-W49"]["invoices_received"] == 0


def test_timeline_keeps_newest_events(api: TestClient, world: World, db: Session) -> None:
    """REP-08: a very long history keeps the newest events, returned oldest first."""
    inv, _ = clean_invoice(api, world, db, qty="10")
    org_id = world.project.organization_id
    start = datetime.now(UTC) - timedelta(days=30)
    for i in range(520):
        db.add(
            AuditLog(
                organization_id=org_id,
                actor_type="system",
                action="invoice.noise",
                entity_type="invoice",
                entity_id=uuid.UUID(inv["id"]),
                created_at=start + timedelta(seconds=i),
            )
        )
    db.flush()
    as_user(api, world.controller)
    timeline = get(api, f"/invoices/{inv['id']}/timeline")
    actions = [t["action"] for t in timeline]
    assert "approval.requested" in actions  # the newest real events are not cut off
    stamps = [t["created_at"] for t in timeline]
    assert stamps == sorted(stamps)


def test_po_timeline_hides_amounts_from_site_supervisors(
    api: TestClient, world: World, db: Session
) -> None:
    """F2 -> F4 handoff (SEC-06): audit snapshots on the PO timeline carry amounts."""
    po = sent_po(api, world)
    as_user(api, world.site)
    timeline = get(api, f"/purchase-orders/{po['id']}/timeline")
    assert timeline and all(t["before"] is None and t["after"] is None for t in timeline)
    as_user(api, world.procurement)
    assert any(t["after"] for t in get(api, f"/purchase-orders/{po['id']}/timeline"))
