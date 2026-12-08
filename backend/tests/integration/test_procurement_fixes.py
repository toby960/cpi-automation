"""Regression tests for the procurement QA findings (the QA_PROCUREMENT QA review),
SEC-05, SEC-06 and APR-06."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog
from app.modules.documents.models import DocumentType
from app.modules.notifications.models import Notification
from app.modules.organizations.models import Organization
from app.modules.projects.models import ProjectStatus
from app.modules.vendors.models import Vendor
from tests.factories import make_project, make_vendor
from tests.integration.test_requisitions_sourcing import approved_requisition, req_body
from tests.pdf_builder import build_pdf
from tests.po_helpers import World, as_user, po_body, post, receive, sent_po

pytestmark = pytest.mark.db
API = "/api/v1"


def _today() -> date:
    return datetime.now(UTC).date()


def _org(db: Session, w: World) -> Organization:
    return db.get_one(Organization, w.project.organization_id)


def _quote_body(vendor: Vendor, qty: str = "100", price: str = "120.00", **over: Any) -> dict:
    return {
        "vendor_id": str(vendor.id),
        "quote_number": f"Q-{vendor.vendor_code}",
        "delivery_days": 5,
        "lines": [
            {
                "description": "W14x30 beam",
                "quantity": qty,
                "unit_of_measure": "ea",
                "unit_price": price,
            }
        ],
        **over,
    }


def _vendors(db: Session, w: World) -> dict[str, Vendor]:
    org = _org(db, w)
    return {
        k: make_vendor(db, org, f"V-{k.upper()}", contact_email=f"{k}@supplier.example")
        for k in ("a", "b", "c")
    }


# --- PROC-01 -----------------------------------------------------------------------------------


def test_sent_po_cannot_be_resubmitted_or_returned_to_draft(api: TestClient, world: World) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "40")
    as_user(api, world.procurement)
    po = api.get(f"{API}/purchase-orders/{po['id']}").json()
    assert po["status"] == "partially_received"
    r = api.post(f"{API}/purchase-orders/{po['id']}/submit", json={"version": po["version"]})
    assert r.status_code == 409, r.text
    assert "change order" in r.json()["error"]["message"]
    r = api.patch(
        f"{API}/purchase-orders/{po['id']}", json={"version": po["version"], "notes": "x"}
    )
    assert r.status_code == 409


def test_rejected_change_order_restores_previous_approved_revision(
    api: TestClient, world: World
) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "40")
    as_user(api, world.procurement)
    po = api.get(f"{API}/purchase-orders/{po['id']}").json()
    line = po["lines"][0]
    revised = post(
        api,
        f"/purchase-orders/{po['id']}/revise",
        {
            "version": po["version"],
            "reason": "Price increase",
            "notes": "Original note",
            "lines": [
                {
                    "id": line["id"],
                    "description": line["description"],
                    "quantity_ordered": "100",
                    "unit_of_measure": "ea",
                    "unit_price": "130.00",
                    "cost_code_id": world.cost_code_id,
                }
            ],
        },
    )
    assert revised["status"] == "pending_approval" and revised["revision"] == 2
    as_user(api, world.pm)
    rejected = post(
        api,
        f"/purchase-orders/{po['id']}/reject",
        {"version": revised["version"], "reason": "no extra"},
    )
    assert rejected["status"] == "partially_received"
    assert rejected["revision"] == 3
    assert rejected["lines"][0]["unit_price"] == "120.0000"
    assert rejected["total_amount"] == "12000.00"
    # PROC-11: the rejection reason is not shown as the PO's note/status reason.
    assert rejected["status_reason"] is None
    assert any("no extra" in v["change_reason"] for v in rejected["versions"])


# --- PROC-10 / PROC-14 ---------------------------------------------------------------------------


def test_acknowledge_keeps_receiving_status_and_happens_once(api: TestClient, world: World) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "40")
    as_user(api, world.procurement)
    po = api.get(f"{API}/purchase-orders/{po['id']}").json()
    acked = post(
        api,
        f"/purchase-orders/{po['id']}/acknowledge",
        {"version": po["version"], "vendor_reference": "SO-1"},
    )
    assert acked["status"] == "partially_received"
    assert acked["vendor_reference"] == "SO-1"
    r = api.post(
        f"{API}/purchase-orders/{po['id']}/acknowledge",
        json={"version": acked["version"], "vendor_reference": "SO-2"},
    )
    assert r.status_code == 409
    assert api.get(f"{API}/purchase-orders/{po['id']}").json()["vendor_reference"] == "SO-1"


def test_no_op_change_order_refused(api: TestClient, world: World) -> None:
    po = sent_po(api, world)
    line = po["lines"][0]
    r = api.post(
        f"{API}/purchase-orders/{po['id']}/revise",
        json={
            "version": po["version"],
            "reason": "nothing really",
            "lines": [
                {
                    "id": line["id"],
                    "description": line["description"],
                    "quantity_ordered": line["quantity_ordered"],
                    "unit_of_measure": line["unit_of_measure"],
                    "unit_price": line["unit_price"],
                    "cost_code_id": world.cost_code_id,
                }
            ],
        },
    )
    assert r.status_code == 422 and "no changes" in r.json()["error"]["message"].lower()


def test_cancel_same_state_message(api: TestClient, world: World) -> None:
    as_user(api, world.procurement)
    po = post(api, "/purchase-orders", po_body(world), 201)
    po = post(
        api, f"/purchase-orders/{po['id']}/cancel", {"version": po["version"], "reason": "dup"}
    )
    r = api.post(
        f"{API}/purchase-orders/{po['id']}/cancel", json={"version": po["version"], "reason": "dup"}
    )
    assert r.status_code == 409
    assert "already cancelled" in r.json()["error"]["message"]


# --- APR-06 --------------------------------------------------------------------------------------


def test_po_editor_cannot_approve_the_revision_they_edited(api: TestClient, world: World) -> None:
    as_user(api, world.procurement)
    po = post(api, "/purchase-orders", po_body(world, qty="10", price="40.00"), 201)
    as_user(api, world.owner)
    line = po["lines"][0]
    edited = api.patch(
        f"{API}/purchase-orders/{po['id']}",
        json={
            "version": po["version"],
            "lines": [
                {
                    "id": line["id"],
                    "description": line["description"],
                    "quantity_ordered": "10",
                    "unit_of_measure": "ea",
                    "unit_price": "45.00",
                    "cost_code_id": world.cost_code_id,
                }
            ],
        },
    )
    assert edited.status_code == 200, edited.text
    as_user(api, world.procurement)
    po = post(api, f"/purchase-orders/{po['id']}/submit", {"version": edited.json()["version"]})
    as_user(api, world.owner)
    r = api.post(f"{API}/purchase-orders/{po['id']}/approve", json={"version": po["version"]})
    assert r.status_code == 403, r.text
    as_user(api, world.pm)
    ok = post(api, f"/purchase-orders/{po['id']}/approve", {"version": po["version"]})
    assert ok["status"] == "approved"


# --- SEC-06 --------------------------------------------------------------------------------------


def test_site_supervisor_sees_no_prices(api: TestClient, world: World, db: Session) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    detail = api.get(f"{API}/purchase-orders/{po['id']}").json()
    assert detail["total_amount"] is None and detail["subtotal"] is None
    assert detail["lines"][0]["unit_price"] is None and detail["lines"][0]["line_total"] is None
    assert detail["lines"][0]["quantity_ordered"] == "100.0000"
    assert all(a["amount_at_decision"] is None for a in detail["approvals"])
    assert all(v["snapshot_json"] == {} for v in detail["versions"])
    listing = api.get(f"{API}/purchase-orders").json()
    assert listing["items"][0]["total_amount"] is None
    req = post(api, "/requisitions", req_body(world), 201)
    assert req["estimated_total"] is None
    assert req["lines"][0]["estimated_unit_price"] is None
    assert api.get(f"{API}/requisitions").json()["items"][0]["estimated_total"] is None
    # Roles with invoices:read still see money.
    as_user(api, world.pm)
    assert api.get(f"{API}/purchase-orders/{po['id']}").json()["total_amount"] == "12000.00"
    assert api.get(f"{API}/requisitions/{req['id']}").json()["estimated_total"] == "12000.00"


# --- SEC-05 --------------------------------------------------------------------------------------


def test_vendor_payment_details_only_owner_or_finance(
    api: TestClient, world: World, db: Session
) -> None:
    vendor = db.get_one(Vendor, world.vendor_id)
    as_user(api, world.procurement)
    v = api.get(f"{API}/vendors/{vendor.id}").json()
    for field in ("remit_to_address", "external_accounting_id"):
        r = api.patch(f"{API}/vendors/{vendor.id}", json={"version": v["version"], field: "X"})
        assert r.status_code == 403, r.text
    r = api.post(
        f"{API}/vendors",
        json={
            "vendor_code": "V-NEWX",
            "legal_name": "New X LLC",
            "display_name": "New X",
            "remit_to_address": "PO Box 1",
        },
    )
    assert r.status_code == 403
    # Other fields remain editable by procurement.
    ok = api.patch(
        f"{API}/vendors/{vendor.id}", json={"version": v["version"], "contact_name": "Al"}
    )
    assert ok.status_code == 200
    as_user(api, world.controller)
    changed = api.patch(
        f"{API}/vendors/{vendor.id}",
        json={"version": ok.json()["version"], "remit_to_address": "PO Box 42, Springfield"},
    )
    assert changed.status_code == 200, changed.text
    audit = db.scalars(
        select(AuditLog).where(
            AuditLog.entity_id == vendor.id, AuditLog.action == "vendor.payment_details_changed"
        )
    ).one()
    assert audit.before_json == {"remit_to_address": None}
    assert audit.after_json == {"remit_to_address": "PO Box 42, Springfield"}
    notified = set(
        db.scalars(
            select(Notification.user_id).where(
                Notification.kind == "vendor_payment_details_changed"
            )
        )
    )
    assert world.owner.id in notified and world.controller.id not in notified


# --- PROC-02 / PROC-03 / PROC-07 ----------------------------------------------------------------


def test_short_quantity_quote_is_not_recommended(
    api: TestClient, world: World, db: Session
) -> None:
    v = _vendors(db, world)
    req = approved_requisition(api, world)
    as_user(api, world.procurement)
    post(api, f"/requisitions/{req['id']}/quotations", _quote_body(v["a"], qty="1", price="1"), 201)
    req = post(
        api, f"/requisitions/{req['id']}/quotations", _quote_body(v["b"], price="120.00"), 201
    )
    short_id = next(q["id"] for q in req["quotations"] if q["vendor_id"] == str(v["a"].id))
    full_id = next(q["id"] for q in req["quotations"] if q["vendor_id"] == str(v["b"].id))
    assert req["comparison"]["recommended_quotation_id"] == full_id
    ev = next(e for e in req["comparison"]["evaluations"] if e["quotation_id"] == short_id)
    assert ev["quantity_short"] is True
    r = api.post(
        f"{API}/requisitions/{req['id']}/select-quotation", json={"quotation_id": short_id}
    )
    assert r.status_code == 422 and "reason" in r.json()["error"]["message"]


@pytest.mark.parametrize(
    "line_over,header_over",
    [
        ({"unit_price": "-110"}, {}),
        ({"unit_price": "0"}, {}),  # VER-01: a free quote would be "recommended"
        ({"quantity": "-1"}, {}),
        ({"quantity": "0"}, {}),
        ({}, {"shipping_amount": "-50"}),
        ({}, {"tax_amount": "-1"}),
        ({}, {"total_amount": "1.00"}),
        ({"line_total": "5.00"}, {}),
        ({}, {"quote_date": "2026-12-10", "valid_until": "2026-12-01"}),
    ],
)
def test_quote_values_validated(
    api: TestClient,
    world: World,
    db: Session,
    line_over: dict[str, str],
    header_over: dict[str, str],
) -> None:
    v = _vendors(db, world)
    req = approved_requisition(api, world)
    as_user(api, world.procurement)
    body = _quote_body(v["a"], **header_over)
    body["lines"][0].update(line_over)
    r = api.post(f"{API}/requisitions/{req['id']}/quotations", json=body)
    assert r.status_code == 422, r.text


def test_foreign_currency_quote_refused(api: TestClient, world: World, db: Session) -> None:
    v = _vendors(db, world)
    req = approved_requisition(api, world)
    as_user(api, world.procurement)
    r = api.post(
        f"{API}/requisitions/{req['id']}/quotations", json=_quote_body(v["a"], currency="EUR")
    )
    assert r.status_code == 422
    assert "USD" in r.json()["error"]["message"] and "EUR" in r.json()["error"]["message"]


def test_matching_total_accepted(api: TestClient, world: World, db: Session) -> None:
    v = _vendors(db, world)
    req = approved_requisition(api, world)
    as_user(api, world.procurement)
    req = post(
        api,
        f"/requisitions/{req['id']}/quotations",
        _quote_body(v["a"], shipping_amount="50.00", total_amount="12050.00"),
        201,
    )
    assert req["quotations"][0]["total_amount"] == "12050.00"


# --- PROC-08 -------------------------------------------------------------------------------------


def test_selection_can_change_before_conversion(api: TestClient, world: World, db: Session) -> None:
    v = _vendors(db, world)
    req = approved_requisition(api, world)
    as_user(api, world.procurement)
    post(api, f"/requisitions/{req['id']}/quotations", _quote_body(v["a"], price="120"), 201)
    req = post(api, f"/requisitions/{req['id']}/quotations", _quote_body(v["b"], price="125"), 201)
    a_id = next(q["id"] for q in req["quotations"] if q["vendor_id"] == str(v["a"].id))
    b_id = next(q["id"] for q in req["quotations"] if q["vendor_id"] == str(v["b"].id))
    req = post(api, f"/requisitions/{req['id']}/select-quotation", {"quotation_id": a_id})
    r = api.post(f"{API}/requisitions/{req['id']}/select-quotation", json={"quotation_id": b_id})
    assert r.status_code == 422 and "reason" in r.json()["error"]["message"]
    req = post(
        api,
        f"/requisitions/{req['id']}/select-quotation",
        {"quotation_id": b_id, "reason": "Vendor A cannot meet the mill-cert requirement"},
    )
    assert req["selected_quotation_id"] == b_id
    statuses = {q["id"]: q["status"] for q in req["quotations"]}
    assert statuses == {a_id: "rejected", b_id: "accepted"}
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "quotation.selection_changed"))
    converted = post(api, f"/requisitions/{req['id']}/convert", {"version": req["version"]})
    r = api.post(
        f"{API}/requisitions/{req['id']}/select-quotation",
        json={"quotation_id": a_id, "reason": "change again"},
    )
    assert r.status_code == 409
    assert converted["status"] == "converted"


def test_ineligible_quote_message_is_not_blank(api: TestClient, world: World, db: Session) -> None:
    v = _vendors(db, world)
    req = approved_requisition(api, world)
    as_user(api, world.procurement)
    req = post(
        api,
        f"/requisitions/{req['id']}/quotations",
        _quote_body(v["a"], valid_until=(_today() - timedelta(days=1)).isoformat()),
        201,
    )
    r = api.post(
        f"{API}/requisitions/{req['id']}/select-quotation",
        json={"quotation_id": req["quotations"][0]["id"], "reason": "x"},
    )
    assert r.status_code == 422
    assert not r.json()["error"]["message"].rstrip().endswith(":")


# --- PROC-09 -------------------------------------------------------------------------------------


def test_manual_quote_can_cite_a_quotation_document(
    api: TestClient, world: World, db: Session
) -> None:
    v = _vendors(db, world)
    req = approved_requisition(api, world)
    as_user(api, world.procurement)
    pdf = build_pdf(["QUOTATION", "Some unreadable quote"])
    doc = api.post(
        f"{API}/documents",
        files={"file": ("q.pdf", pdf, "application/pdf")},
        data={"document_type": "quotation"},
    ).json()["document"]
    # Extraction has not been reviewed: the from-document route explains the alternatives.
    r = api.post(
        f"{API}/requisitions/{req['id']}/quotations/from-document",
        json={"document_id": doc["id"]},
    )
    assert r.status_code == 422 and "manually" in r.json()["error"]["message"]
    req = post(
        api,
        f"/requisitions/{req['id']}/quotations",
        {**_quote_body(v["a"]), "source_document_id": doc["id"]},
        201,
    )
    assert req["quotations"][0]["source_document_id"] == doc["id"]
    again = api.post(
        f"{API}/requisitions/{req['id']}/quotations",
        json={**_quote_body(v["b"]), "source_document_id": doc["id"]},
    )
    assert again.status_code == 409
    assert DocumentType.QUOTATION.value == doc["document_type"]


# --- PROC-15 -------------------------------------------------------------------------------------


def test_requisition_and_quote_create_idempotent(
    api: TestClient, world: World, db: Session
) -> None:
    as_user(api, world.site)
    h = {"Idempotency-Key": "req-key-0001"}
    a = api.post(f"{API}/requisitions", json=req_body(world), headers=h)
    b = api.post(f"{API}/requisitions", json=req_body(world), headers=h)
    assert a.status_code == 201 and b.status_code in (200, 201)
    assert a.json()["id"] == b.json()["id"]
    c = api.post(f"{API}/requisitions", json=req_body(world, notes="other"), headers=h)
    assert c.status_code == 409

    v = _vendors(db, world)
    req = approved_requisition(api, world)
    as_user(api, world.procurement)
    h = {"Idempotency-Key": "quote-key-0001"}
    q1 = api.post(f"{API}/requisitions/{req['id']}/quotations", json=_quote_body(v["a"]), headers=h)
    q2 = api.post(f"{API}/requisitions/{req['id']}/quotations", json=_quote_body(v["a"]), headers=h)
    assert q1.status_code == 201 and len(q2.json()["quotations"]) == 1
    dup = api.post(f"{API}/requisitions/{req['id']}/quotations", json=_quote_body(v["a"]))
    assert dup.status_code == 409  # same vendor, same quote number


# --- PROC-17 -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "over", [{"quantity": "0"}, {"quantity": "-1"}, {"estimated_unit_price": "-5"}]
)
def test_requisition_line_values_validated(
    api: TestClient, world: World, over: dict[str, str]
) -> None:
    as_user(api, world.site)
    body = req_body(world)
    body["lines"][0].update(over)
    assert api.post(f"{API}/requisitions", json=body).status_code == 422


# --- PROC-06 -------------------------------------------------------------------------------------


def test_budget_current_respects_effective_date(api: TestClient, world: World) -> None:
    as_user(api, world.controller)
    pid = world.project.id
    today = _today()

    def revise(amount: str, when: date, reason: str | None = "change") -> None:
        post(
            api,
            f"/projects/{pid}/budget-revisions",
            {
                "cost_code_id": world.cost_code_id,
                "budget_amount": amount,
                "effective_date": when.isoformat(),
                "reason": reason,
            },
            201,
        )

    revise("1000.00", today - timedelta(days=30), None)
    revise("5000.00", today - timedelta(days=3))
    revise("111.11", today - timedelta(days=100))  # back-dated: superseded by the later date
    revise("222.22", today + timedelta(days=200))  # future: not yet in force
    budget = api.get(f"{API}/projects/{pid}/budget").json()
    assert budget["total_budget"] == "5000.00"
    assert budget["lines"][0]["version"] == 2


# --- PROC-12 -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status", [ProjectStatus.DRAFT, ProjectStatus.ON_HOLD, ProjectStatus.COMPLETED]
)
def test_only_active_projects_take_new_purchases(
    api: TestClient, world: World, db: Session, status: ProjectStatus
) -> None:
    org = _org(db, world)
    project = make_project(db, org, f"P-{status.value[:4].upper()}")
    project.status = status
    db.flush()
    as_user(api, world.procurement)
    body = po_body(world)
    body["project_id"] = str(project.id)
    r = api.post(f"{API}/purchase-orders", json=body)
    assert r.status_code == 422 and "active" in r.json()["error"]["message"]
    r2 = api.post(f"{API}/requisitions", json=req_body(world, project_id=str(project.id)))
    assert r2.status_code == 422 and r2.json()["error"]["message"] == r.json()["error"]["message"]


def test_project_status_transitions(api: TestClient, world: World, db: Session) -> None:
    org = _org(db, world)
    project = make_project(db, org, "P-DONE")
    project.status = ProjectStatus.COMPLETED
    db.flush()
    as_user(api, world.owner)
    r = api.patch(f"{API}/projects/{project.id}", json={"version": 1, "status": "draft"})
    assert r.status_code == 409
    as_user(api, world.controller)
    r = api.post(
        f"{API}/projects/{project.id}/budget-revisions",
        json={
            "cost_code_id": world.cost_code_id,
            "budget_amount": "10.00",
            "effective_date": _today().isoformat(),
        },
    )
    assert r.status_code == 422


# --- PROC-18 / PROC-19 ---------------------------------------------------------------------------


def test_delivery_unit_case_insensitive_and_date_checks(api: TestClient, world: World) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "10", line={"unit_of_measure": "EA"})
    old = (datetime.now(UTC) - timedelta(days=3650)).isoformat()
    receive(api, po, "10", expect=422, received_at=old)


def test_delivery_ticket_document_checks(api: TestClient, world: World) -> None:
    po = sent_po(api, world)
    as_user(api, world.procurement)
    invoice_doc = api.post(
        f"{API}/documents",
        files={"file": ("i.pdf", build_pdf(["INVOICE", "x"]), "application/pdf")},
        data={"document_type": "invoice"},
    ).json()["document"]
    receive(api, po, "10", expect=422, source_document_id=invoice_doc["id"])
    ticket = api.post(
        f"{API}/documents",
        files={"file": ("t.pdf", build_pdf(["DELIVERY TICKET", "40 beams"]), "application/pdf")},
        data={"document_type": "delivery_ticket"},
    ).json()["document"]
    receive(api, po, "10", source_document_id=ticket["id"])
    receive(api, po, "10", expect=409, source_document_id=ticket["id"])


# --- PROC-20 -------------------------------------------------------------------------------------


def test_rfq_due_date_and_draft_cancel(api: TestClient, world: World, db: Session) -> None:
    v = _vendors(db, world)
    req = approved_requisition(api, world)
    as_user(api, world.procurement)
    past = (_today() - timedelta(days=3)).isoformat()
    r = api.post(
        f"{API}/requisitions/{req['id']}/rfqs",
        json={"vendor_ids": [str(v["a"].id)], "response_due_date": past},
    )
    assert r.status_code == 422
    req = post(api, f"/requisitions/{req['id']}/rfqs", {"vendor_ids": [str(v["a"].id)]}, 201)
    rfq_id = req["rfqs"][0]["id"]
    req = post(api, f"/rfqs/{rfq_id}/cancel")
    assert req["rfqs"][0]["status"] == "cancelled"
    assert api.post(f"{API}/rfqs/{rfq_id}/send").status_code == 409


# --- PROC-21 / PROC-22 ---------------------------------------------------------------------------


def test_requisition_edit_error_grammar(api: TestClient, world: World) -> None:
    req = approved_requisition(api, world)
    as_user(api, world.site)
    r = api.patch(f"{API}/requisitions/{req['id']}", json={"version": req["version"], "notes": "x"})
    assert r.status_code == 409
    assert r.json()["error"]["message"].startswith("An approved requisition")


def test_vendor_activity_and_searches(api: TestClient, world: World, db: Session) -> None:
    po = sent_po(api, world)
    as_user(api, world.procurement)
    act = api.get(f"{API}/vendors/{world.vendor_id}/activity")
    assert act.status_code == 200, act.text
    assert any(p["po_number"] == po["po_number"] for p in act.json()["purchase_orders"])
    as_user(api, world.site)
    receive(api, po, "5")
    req = post(api, "/requisitions", req_body(world), 201)
    found = api.get(f"{API}/requisitions", params={"q": req["requisition_number"]}).json()
    assert found["total"] == 1
    assert api.get(f"{API}/requisitions", params={"q": "NOPE-0000"}).json()["total"] == 0
    dl = api.get(f"{API}/deliveries", params={"q": po["po_number"]}).json()
    assert dl["total"] == 1
    assert api.get(f"{API}/deliveries", params={"q": "NOPE"}).json()["total"] == 0


def test_delivery_already_disputed_message(api: TestClient, world: World) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    d = receive(api, po, "10")
    post(api, f"/deliveries/{d['id']}/dispute", {"reason": "wrong grade"})
    r = api.post(f"{API}/deliveries/{d['id']}/dispute", json={"reason": "wrong grade"})
    assert (
        r.status_code == 409 and r.json()["error"]["message"] == "This delivery is already disputed"
    )
