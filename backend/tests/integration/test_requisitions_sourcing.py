"""Phase 7 end to end: requisition -> approval -> RFQ -> quotes -> comparison ->
human selection -> draft PO (CLAUDE.md §12.1 steps 1-7)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.extraction.pipeline import SessionScope
from app.ai.providers.mock import MockLLMProvider
from app.modules.audit.models import AuditLog
from app.modules.notifications.models import Communication, Notification
from app.modules.organizations.models import Organization
from app.modules.purchase_orders.models import PurchaseOrder
from app.modules.vendors.models import Vendor
from app.workers.runner import run_once
from tests.factories import make_vendor
from tests.pdf_builder import build_pdf
from tests.po_helpers import World, as_user, post

pytestmark = pytest.mark.db
API = "/api/v1"
NEEDED = (datetime.now(UTC).date() + timedelta(days=14)).isoformat()


def suppliers(db: Session, w: World) -> dict[str, Vendor]:
    org = db.get_one(Organization, w.project.organization_id)
    return {
        "abc": make_vendor(db, org, "V-ABC", contact_email="quotes@abc-steel.example"),
        "prairie": make_vendor(db, org, "V-PRA", contact_email="sales@prairie.example"),
        "lake": make_vendor(db, org, "V-LAKE", contact_email="bids@lakeshore.example"),
        "noemail": make_vendor(db, org, "V-NOMAIL"),
        "pending": make_vendor(
            db, org, "V-PEND", approved_vendor=False, contact_email="x@pending.example"
        ),
    }


def req_body(w: World, **over: Any) -> dict[str, Any]:
    return {
        "project_id": str(w.project.id),
        "needed_by_date": NEEDED,
        "delivery_location": "Gate 2 laydown yard",
        "justification": "Level 3 framing (fictional)",
        "lines": [
            {
                "description": "W14x30 steel beam, 30 ft",
                "quantity": "100",
                "unit_of_measure": "ea",
                "estimated_unit_price": "120",
                "cost_code_id": w.cost_code_id,
            }
        ],
        **over,
    }


def approved_requisition(api: TestClient, w: World) -> dict[str, Any]:
    as_user(api, w.site)
    req = post(api, "/requisitions", req_body(w), 201)
    req = post(api, f"/requisitions/{req['id']}/submit", {"version": req["version"]})
    as_user(api, w.pm)
    post(api, f"/approvals/{req['approval_request_id']}/decision", {"decision": "approve"})
    return api.get(f"{API}/requisitions/{req['id']}").json()


def quote(
    api: TestClient,
    req: dict[str, Any],
    vendor: Vendor,
    price: str,
    days: int,
    terms: str = "Net 30",
) -> dict[str, Any]:
    return post(
        api,
        f"/requisitions/{req['id']}/quotations",
        {
            "vendor_id": str(vendor.id),
            "quote_number": f"Q-{vendor.vendor_code}",
            "delivery_days": days,
            "payment_terms": terms,
            "lines": [
                {
                    "description": "W14x30 beam",
                    "quantity": "100",
                    "unit_of_measure": "ea",
                    "unit_price": price,
                }
            ],
        },
        201,
    )


def test_full_story_requisition_to_draft_po(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    v = suppliers(db, world)
    # 1. The foreman requests 100 beams. An incomplete request asks for clarification.
    as_user(api, world.site)
    draft = post(api, "/requisitions", req_body(world, delivery_location=None), 201)
    assert draft["requisition_number"].startswith("REQ-")
    r = api.post(f"{API}/requisitions/{draft['id']}/submit", json={"version": draft["version"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "requisition_incomplete"
    assert any("delivered" in q for q in r.json()["error"]["details"]["questions"])
    fixed = api.patch(
        f"{API}/requisitions/{draft['id']}",
        json={"version": draft["version"], "delivery_location": "Gate 2"},
    ).json()
    submitted = post(api, f"/requisitions/{draft['id']}/submit", {"version": fixed["version"]})
    assert submitted["status"] == "pending_approval"

    # The requester cannot approve their own request; the project manager does.
    deny = api.post(
        f"{API}/approvals/{submitted['approval_request_id']}/decision", json={"decision": "approve"}
    )
    assert deny.status_code == 403
    as_user(api, world.pm)
    post(api, f"/approvals/{submitted['approval_request_id']}/decision", {"decision": "approve"})
    as_user(api, world.procurement)
    req = api.get(f"{API}/requisitions/{draft['id']}").json()
    assert req["status"] == "approved"
    assert db.scalar(
        select(Notification.id).where(
            Notification.user_id == world.procurement.id, Notification.kind == "requisition_ready"
        )
    )

    # 2. RFQs only to active, approved vendors with an email.
    for bad in ("noemail", "pending"):
        r = api.post(
            f"{API}/requisitions/{req['id']}/rfqs",
            json={"vendor_ids": [str(v["abc"].id), str(v[bad].id)]},
        )
        assert r.status_code == 422
    req = post(
        api,
        f"/requisitions/{req['id']}/rfqs",
        {
            "vendor_ids": [str(v[k].id) for k in ("abc", "prairie", "lake")],
            "message": "Mill certs required.",
        },
        201,
    )
    rfq = req["rfqs"][0]
    assert "100 ea" in rfq["message_body"] and "Mill certs required." in rfq["message_body"]
    req = post(api, f"/rfqs/{rfq['id']}/send")
    assert req["status"] == "sourcing"
    while run_once(worker_scope) is not None:
        pass
    sent = db.scalars(select(Communication).where(Communication.related_entity_id == rfq["id"]))
    assert {c.recipient for c in sent if c.status == "sent"} == {
        "quotes@abc-steel.example",
        "sales@prairie.example",
        "bids@lakeshore.example",
    }

    # 3-5. Three quotations; deterministic comparison recommends the cheapest on-time one.
    abc = quote(api, req, v["abc"], "120.00", 7)
    quote(api, req, v["prairie"], "118.00", 21)
    req = quote(api, req, v["lake"], "125.00", 5, "Net 60")
    abc_id = abc["quotations"][0]["id"]
    comp = req["comparison"]
    assert comp["recommended_quotation_id"] == abc_id
    assert any("Vendor V-PRA is cheaper by 200.00" in x for x in comp["reasons"])
    assert {r["status"] for r in req["rfqs"][0]["recipients"]} == {"responded"}

    # A person selects. Deviating from the recommendation needs a reason.
    prairie_id = next(q["id"] for q in req["quotations"] if q["vendor_name"] == "Vendor V-PRA")
    r = api.post(
        f"{API}/requisitions/{req['id']}/select-quotation", json={"quotation_id": prairie_id}
    )
    assert r.status_code == 422 and "needs a reason" in r.json()["error"]["message"]
    req = post(api, f"/requisitions/{req['id']}/select-quotation", {"quotation_id": abc_id})
    assert req["selected_quotation_id"] == abc_id
    assert {q["vendor_name"]: q["status"] for q in req["quotations"]} == {
        "Vendor V-ABC": "accepted",
        "Vendor V-PRA": "rejected",
        "Vendor V-LAKE": "rejected",
    }
    audit = db.scalars(select(AuditLog).where(AuditLog.action == "quotation.selected")).one()
    assert audit.after_json["followed_recommendation"] is True

    # 7. Convert to a *draft* PO: nothing is ordered until the PO itself is approved.
    converted = post(api, f"/requisitions/{req['id']}/convert", {"version": req["version"]})
    assert converted["status"] == "converted"
    po = api.get(f"{API}/purchase-orders/{converted['created_purchase_order_id']}").json()
    assert po["status"] == "draft" and po["vendor"]["id"] == str(v["abc"].id)
    assert po["total_amount"] == "12000.00"
    assert po["lines"][0]["unit_price"] == "120.0000"
    po_row = db.get_one(PurchaseOrder, po["id"])
    assert str(po_row.requisition_id) == req["id"]
    assert str(po_row.selected_quotation_id) == abc_id
    again = api.post(
        f"{API}/requisitions/{req['id']}/convert", json={"version": converted["version"]}
    )
    assert again.status_code == 409


def test_information_request_loop(api: TestClient, world: World, db: Session) -> None:
    as_user(api, world.site)
    req = post(api, "/requisitions", req_body(world), 201)
    req = post(api, f"/requisitions/{req['id']}/submit", {"version": req["version"]})
    as_user(api, world.procurement)
    req = post(
        api,
        f"/requisitions/{req['id']}/request-information",
        {"version": req["version"], "message": "Which steel grade: A992 or A36?"},
    )
    assert req["status"] == "needs_information"
    assert db.scalar(
        select(Notification.id).where(
            Notification.user_id == world.site.id,
            Notification.kind == "requisition_needs_information",
        )
    )
    as_user(api, world.site)
    edited = api.patch(
        f"{API}/requisitions/{req['id']}",
        json={
            "version": req["version"],
            "lines": [
                {
                    "description": "W14x30 beam, A992",
                    "quantity": "100",
                    "unit_of_measure": "ea",
                    "specifications": {"grade": "A992"},
                    "cost_code_id": world.cost_code_id,
                }
            ],
        },
    )
    assert edited.status_code == 200, edited.text
    again = post(api, f"/requisitions/{req['id']}/submit", {"version": edited.json()["version"]})
    assert again["status"] == "pending_approval" and again["information_request"] is None


def test_question_history_survives_resubmission(api: TestClient, world: World) -> None:
    """The question disappears from ``information_request`` on resubmit; the history keeps it,
    with the fields edited in reply and who resubmitted (rebuilt from the audit log)."""
    as_user(api, world.site)
    req = post(api, "/requisitions", req_body(world), 201)
    assert req["questions"] == []
    req = post(api, f"/requisitions/{req['id']}/submit", {"version": req["version"]})
    as_user(api, world.procurement)
    req = post(
        api,
        f"/requisitions/{req['id']}/request-information",
        {"version": req["version"], "message": "Which gate? Crane on site?"},
    )
    [open_q] = req["questions"]
    assert open_q["question"] == "Which gate? Crane on site?"
    assert open_q["asked_by"] and open_q["closed_at"] is None and open_q["outcome"] is None

    as_user(api, world.site)
    edited = api.patch(
        f"{API}/requisitions/{req['id']}",
        json={
            "version": req["version"],
            "delivery_location": "Gate 3",
            "notes": "Crane Tue AM",
            # Sent unchanged, as the edit form does: not reported as changed.
            "needed_by_date": req["needed_by_date"],
        },
    )
    assert edited.status_code == 200, edited.text
    req = post(api, f"/requisitions/{req['id']}/submit", {"version": edited.json()["version"]})
    assert req["information_request"] is None
    [done] = req["questions"]
    assert done["question"] == "Which gate? Crane on site?"
    assert done["changed_fields"] == ["delivery_location", "notes"]
    assert done["outcome"] == "resubmitted" and done["closed_by"] and done["closed_at"]

    # A second round is a separate entry; the first stays closed.
    as_user(api, world.procurement)
    req = post(
        api,
        f"/requisitions/{req['id']}/request-information",
        {"version": req["version"], "message": "Partial delivery OK?"},
    )
    assert [q["question"] for q in req["questions"]] == [
        "Which gate? Crane on site?",
        "Partial delivery OK?",
    ]
    assert req["questions"][1]["closed_at"] is None


def test_quotation_from_document_is_traceable(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    v = suppliers(db, world)
    req = approved_requisition(api, world)
    as_user(api, world.procurement)
    pdf = build_pdf(
        [
            "QUOTATION",
            "Vendor: Vendor V-ABC",
            "Quote Number: Q-7781",
            "Quote Date: 2026-12-02",
            "Valid Until: 2027-01-31",
            "Delivery Days: 7",
            "Payment Terms: Net 30",
            "Currency: USD",
            "Line: W14x30 beam | 100 | ea | 121.00 | 12100.00",
            "Subtotal: 12100.00",
            "Total: 12100.00",
        ]
    )
    doc = api.post(
        f"{API}/documents",
        files={"file": ("q.pdf", pdf, "application/pdf")},
        data={"document_type": "quotation"},
    ).json()["document"]
    while run_once(worker_scope, provider=MockLLMProvider()) is not None:
        pass
    req = post(
        api, f"/requisitions/{req['id']}/quotations/from-document", {"document_id": doc["id"]}, 201
    )
    q = req["quotations"][0]
    assert q["vendor_id"] == str(v["abc"].id)  # exact name match, not a guess
    assert q["source_document_id"] == doc["id"]
    assert q["delivery_days"] == 7 and q["quote_number"] == "Q-7781"
    assert q["lines"][0]["mapping"] == "single_line"
    dup = api.post(
        f"{API}/requisitions/{req['id']}/quotations/from-document", json={"document_id": doc["id"]}
    )
    assert dup.status_code == 409


def test_unapproved_requisition_cannot_be_sourced_and_scoping(
    api: TestClient, world: World, db: Session
) -> None:
    v = suppliers(db, world)
    as_user(api, world.site)
    req = post(api, "/requisitions", req_body(world), 201)
    as_user(api, world.procurement)
    r = api.post(f"{API}/requisitions/{req['id']}/rfqs", json={"vendor_ids": [str(v["abc"].id)]})
    assert r.status_code == 409
    as_user(api, world.other_site)  # not assigned to the project
    assert api.get(f"{API}/requisitions/{req['id']}").status_code == 404
    assert api.get(f"{API}/requisitions").json()["total"] == 0
    as_user(api, world.site)
    cancelled = post(
        api,
        f"/requisitions/{req['id']}/cancel",
        {"version": req["version"], "reason": "Ordered by mistake"},
    )
    assert cancelled["status"] == "cancelled"
