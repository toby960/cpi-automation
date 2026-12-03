from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog
from tests.factories import make_vendor
from tests.po_helpers import World, as_user, po_body, post, receive, sent_po

pytestmark = pytest.mark.db
API = "/api/v1"


# --- Purchase order lifecycle ---------------------------------------------------------------


def test_po_numbering_totals_and_draft_edit(api: TestClient, world: World) -> None:
    as_user(api, world.procurement)
    po = post(
        api, "/purchase-orders", po_body(world, tax_amount="990.00", shipping_amount="150"), 201
    )
    assert po["po_number"].startswith("PO-") and po["po_number"].endswith("-0001")
    assert (po["subtotal"], po["total_amount"]) == ("12000.00", "13140.00")
    second = post(api, "/purchase-orders", po_body(world), 201)
    assert second["po_number"].endswith("-0002")

    patched = api.patch(
        f"{API}/purchase-orders/{po['id']}",
        json={
            "version": po["version"],
            "lines": [
                {
                    "id": po["lines"][0]["id"],
                    "description": "Beam",
                    "quantity_ordered": "50",
                    "unit_of_measure": "ea",
                    "unit_price": "120",
                    "cost_code_id": world.cost_code_id,
                },
                {
                    "description": "Bolts",
                    "quantity_ordered": "200",
                    "unit_of_measure": "ea",
                    "unit_price": "0.3333",
                    "cost_code_id": world.cost_code_id,
                },
            ],
        },
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert [ln["line_total"] for ln in body["lines"]] == ["6000.00", "66.66"]
    assert body["subtotal"] == "6066.66"


def test_po_cannot_be_sent_before_approval(api: TestClient, world: World) -> None:
    as_user(api, world.procurement)
    po = post(api, "/purchase-orders", po_body(world), 201)
    r = api.post(f"{API}/purchase-orders/{po['id']}/send", json={"version": po["version"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_state_transition"
    po = post(api, f"/purchase-orders/{po['id']}/submit", {"version": po["version"]})
    r = api.post(f"{API}/purchase-orders/{po['id']}/send", json={"version": po["version"]})
    assert r.status_code == 409


def test_two_step_approval_for_12000_dollars(api: TestClient, world: World, db: Session) -> None:
    as_user(api, world.procurement)
    po = post(api, "/purchase-orders", po_body(world), 201)
    po = post(api, f"/purchase-orders/{po['id']}/submit", {"version": po["version"]})
    assert po["approval_state"]["remaining_steps"] == [
        ["owner", "project_manager"],
        ["finance_controller", "owner"],
    ]

    # The creator cannot approve their own PO even holding an eligible role.
    r = api.post(f"{API}/purchase-orders/{po['id']}/approve", json={"version": po["version"]})
    assert r.status_code == 403

    as_user(api, world.pm)
    po = post(api, f"/purchase-orders/{po['id']}/approve", {"version": po["version"]})
    assert po["status"] == "pending_approval"
    assert po["approval_state"]["remaining_steps"] == [["finance_controller", "owner"]]
    again = api.post(f"{API}/purchase-orders/{po['id']}/approve", json={"version": po["version"]})
    assert again.status_code == 403  # same person cannot fill both steps

    as_user(api, world.controller)
    po = post(api, f"/purchase-orders/{po['id']}/approve", {"version": po["version"]})
    assert po["status"] == "approved"
    assert [(a["approver_role"], a["decision"]) for a in po["approvals"]] == [
        ("project_manager", "approved"),
        ("finance_controller", "approved"),
    ]
    assert all(a["policy_version"] == "purchase_order-5000-15000 v1" for a in po["approvals"])


def test_scenario_7_unauthorized_approval_rejected_and_logged(
    api: TestClient, world: World, db: Session
) -> None:
    as_user(api, world.procurement)
    po = post(api, "/purchase-orders", po_body(world), 201)
    po = post(api, f"/purchase-orders/{po['id']}/submit", {"version": po["version"]})
    as_user(api, world.site)
    r = api.post(f"{API}/purchase-orders/{po['id']}/approve", json={"version": po["version"]})
    assert r.status_code == 403
    as_user(api, world.owner)
    assert api.get(f"{API}/purchase-orders/{po['id']}").json()["status"] == "pending_approval"


def test_denied_eligible_approver_attempt_is_audited(
    api: TestClient, world: World, db: Session
) -> None:
    as_user(api, world.procurement)
    po = post(api, "/purchase-orders", po_body(world, qty="200"), 201)  # $24,000 -> owner only
    po = post(api, f"/purchase-orders/{po['id']}/submit", {"version": po["version"]})
    as_user(api, world.controller)
    r = api.post(f"{API}/purchase-orders/{po['id']}/approve", json={"version": po["version"]})
    assert r.status_code == 403
    denied = db.scalars(select(AuditLog).where(AuditLog.action == "approval.decision_denied")).one()
    assert "cannot approve" in denied.after_json["reason"]


def test_rejection_returns_to_draft(api: TestClient, world: World) -> None:
    as_user(api, world.procurement)
    po = post(api, "/purchase-orders", po_body(world, qty="5"), 201)  # $600: one approver
    po = post(api, f"/purchase-orders/{po['id']}/submit", {"version": po["version"]})
    as_user(api, world.pm)
    po = post(
        api,
        f"/purchase-orders/{po['id']}/reject",
        {"version": po["version"], "reason": "Wrong vendor (fictional)"},
    )
    assert po["status"] == "draft" and po["status_reason"] == "Wrong vendor (fictional)"


def test_stale_version_rejected(api: TestClient, world: World) -> None:
    as_user(api, world.procurement)
    po = post(api, "/purchase-orders", po_body(world), 201)
    post(api, f"/purchase-orders/{po['id']}/submit", {"version": po["version"]})
    r = api.post(f"{API}/purchase-orders/{po['id']}/submit", json={"version": po["version"]})
    assert r.status_code == 409


def test_vendor_must_be_active_and_approved(api: TestClient, world: World, db: Session) -> None:
    org_id = world.project.organization_id
    from app.modules.organizations.models import Organization

    pending = make_vendor(db, db.get_one(Organization, org_id), "V-NEW", approved_vendor=False)
    as_user(api, world.procurement)
    r = api.post(f"{API}/purchase-orders", json={**po_body(world), "vendor_id": str(pending.id)})
    assert r.status_code == 422


def test_idempotent_po_creation(api: TestClient, world: World, db: Session) -> None:
    as_user(api, world.procurement)
    headers = {"Idempotency-Key": "create-po-abc-12345"}
    first = api.post(f"{API}/purchase-orders", json=po_body(world), headers=headers)
    retry = api.post(f"{API}/purchase-orders", json=po_body(world), headers=headers)
    assert first.status_code == 201 and retry.status_code == 201
    assert retry.json()["id"] == first.json()["id"]
    assert retry.headers.get("idempotent-replayed") == "true"
    assert api.get(f"{API}/purchase-orders").json()["total"] == 1
    misuse = api.post(f"{API}/purchase-orders", json=po_body(world, qty="1"), headers=headers)
    assert misuse.status_code == 409


# --- Receiving -------------------------------------------------------------------------------


def test_scenario_2_partial_deliveries(api: TestClient, world: World) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    d1 = receive(api, po, "40")
    assert d1["delivery_number"].endswith("-0001") and d1["status"] == "confirmed"
    after1 = api.get(f"{API}/purchase-orders/{po['id']}").json()
    assert after1["status"] == "partially_received"
    receive(api, po, "35", delivered="38", line={"quantity_damaged": "2", "quantity_rejected": "1"})
    line = api.get(f"{API}/purchase-orders/{po['id']}").json()["lines"][0]
    assert (line["quantity_accepted"], line["quantity_delivered"], line["quantity_remaining"]) == (
        "75.0000",
        "78.0000",
        "25.0000",
    )
    assert line["quantity_damaged"] == "2.0000"


def test_full_receipt_and_reversal_preserve_history(
    api: TestClient, world: World, db: Session
) -> None:
    po = sent_po(api, world, qty="10", price="50")
    as_user(api, world.site)
    d1 = receive(api, po, "10")
    assert api.get(f"{API}/purchase-orders/{po['id']}").json()["status"] == "fully_received"

    # Site supervisors cannot reverse; procurement can, with a reason.
    assert (
        api.post(f"{API}/deliveries/{d1['id']}/reverse", json={"reason": "Wrong PO"}).status_code
        == 403
    )
    as_user(api, world.procurement)
    reversed_ = post(api, f"/deliveries/{d1['id']}/reverse", {"reason": "Logged against wrong PO"})
    assert reversed_["status"] == "reversed"
    po_after = api.get(f"{API}/purchase-orders/{po['id']}").json()
    assert po_after["status"] == "sent"
    assert po_after["lines"][0]["quantity_accepted"] == "0.0000"
    # History is intact: the reversed delivery and its lines are still there, unchanged.
    history = api.get(f"{API}/deliveries", params={"purchase_order_id": po["id"]}).json()
    assert [d["status"] for d in history["items"]] == ["reversed"]
    with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
        db.execute(text("UPDATE delivery_lines SET quantity_accepted = 0"))


def test_over_receipt_requires_authorized_override(
    api: TestClient, world: World, db: Session
) -> None:
    po = sent_po(api, world, qty="10", price="50")
    as_user(api, world.site)
    blocked = receive(api, po, "12", expect=422)
    assert blocked["error"]["code"] == "over_receipt"
    assert blocked["error"]["details"] == [{"line_number": "1", "excess": "2.0000"}]
    denied = receive(api, po, "12", expect=403, over_receipt_reason="Vendor sent extra (fictional)")
    assert denied["error"]["code"] == "permission_denied"
    as_user(api, world.procurement)
    ok = receive(api, po, "12", over_receipt_reason="Vendor sent extra; keeping for phase 2")
    assert ok["lines"][0]["over_receipt_reason"].startswith("Vendor sent extra")
    assert (
        db.scalar(select(AuditLog.id).where(AuditLog.action == "delivery.over_receipt_override"))
        is not None
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        (
            {"quantity_delivered": "5", "quantity_accepted": "5", "quantity_damaged": "1"},
            "cannot exceed",
        ),
        (
            {"quantity_delivered": "5", "quantity_accepted": "5", "unit_of_measure": "box"},
            "differs from the ordered unit",
        ),
    ],
)
def test_receiving_quantity_and_unit_rules(
    api: TestClient, world: World, line: dict[str, str], message: str
) -> None:
    po = sent_po(api, world, qty="10", price="50")
    as_user(api, world.site)
    r = api.post(
        f"{API}/deliveries",
        json={
            "purchase_order_id": po["id"],
            "lines": [{"purchase_order_line_id": po["lines"][0]["id"], **line}],
        },
    )
    assert r.status_code == 422 and message in r.json()["error"]["message"]


def test_cannot_receive_against_unsent_po(api: TestClient, world: World) -> None:
    as_user(api, world.procurement)
    po = post(api, "/purchase-orders", po_body(world), 201)
    r = receive(api, po, "1", expect=409)
    assert "not been sent" in r["error"]["message"]


def test_unassigned_site_supervisor_cannot_see_or_receive(api: TestClient, world: World) -> None:
    po = sent_po(api, world)
    as_user(api, world.other_site)
    assert api.get(f"{API}/purchase-orders").json()["total"] == 0
    assert api.get(f"{API}/purchase-orders/{po['id']}").status_code == 404
    assert receive(api, po, "1", expect=404)["error"]["code"] == "not_found"


def test_idempotent_delivery(api: TestClient, world: World) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    headers = {"Idempotency-Key": "delivery-ticket-778899"}
    body = {
        "purchase_order_id": po["id"],
        "lines": [
            {
                "purchase_order_line_id": po["lines"][0]["id"],
                "quantity_delivered": "40",
                "quantity_accepted": "40",
            }
        ],
    }
    a = api.post(f"{API}/deliveries", json=body, headers=headers)
    b = api.post(f"{API}/deliveries", json=body, headers=headers)
    assert a.json()["id"] == b.json()["id"]
    line = api.get(f"{API}/purchase-orders/{po['id']}").json()["lines"][0]
    assert line["quantity_accepted"] == "40.0000"  # counted once


# --- Change orders ---------------------------------------------------------------------------


def test_change_after_sending_is_versioned_and_needs_reapproval(
    api: TestClient, world: World
) -> None:
    po = sent_po(api, world)  # $12,000
    as_user(api, world.site)
    receive(api, po, "40")
    as_user(api, world.procurement)
    po = api.get(f"{API}/purchase-orders/{po['id']}").json()
    line = po["lines"][0]

    too_low = api.post(
        f"{API}/purchase-orders/{po['id']}/revise",
        json={
            "version": po["version"],
            "reason": "Reduce order",
            "lines": [
                {
                    **{
                        k: line[k]
                        for k in (
                            "id",
                            "description",
                            "unit_of_measure",
                            "unit_price",
                            "cost_code_id",
                        )
                    },
                    "quantity_ordered": "30",
                }
            ],
        },
    )
    assert too_low.status_code == 422  # below the 40 already accepted

    revised = post(
        api,
        f"/purchase-orders/{po['id']}/revise",
        {
            "version": po["version"],
            "reason": "Price increase per vendor letter (fictional)",
            "lines": [
                {
                    **{
                        k: line[k] for k in ("id", "description", "unit_of_measure", "cost_code_id")
                    },
                    "quantity_ordered": "100",
                    "unit_price": "126.00",
                }
            ],
        },
    )
    assert revised["status"] == "pending_approval" and revised["revision"] == 2
    assert revised["total_amount"] == "12600.00"
    assert [v["revision"] for v in revised["versions"]] == [1]
    assert revised["versions"][0]["snapshot_json"]["total_amount"] == "12000.00"
    # Goods keep arriving during re-approval; history is still counted.
    assert revised["lines"][0]["quantity_accepted"] == "40.0000"

    as_user(api, world.pm)
    po2 = post(
        api,
        f"/purchase-orders/{po['id']}/reject",
        {"version": revised["version"], "reason": "Price not agreed (fictional)"},
    )
    assert po2["revision"] == 3 and po2["total_amount"] == "12000.00"
    assert po2["status"] == "partially_received"
    assert [v["revision"] for v in po2["versions"]] == [2, 1]


def test_revision_can_change_tax_and_shipping(api: TestClient, world: World) -> None:
    po = sent_po(api, world, qty="10", price="50")  # $500
    as_user(api, world.procurement)
    line = po["lines"][0]
    revised = post(
        api,
        f"/purchase-orders/{po['id']}/revise",
        {
            "version": po["version"],
            "reason": "Add freight and tax (fictional)",
            "tax_amount": "41.25",
            "shipping_amount": "75.00",
            "lines": [
                {
                    k: line[k]
                    for k in (
                        "id",
                        "description",
                        "quantity_ordered",
                        "unit_of_measure",
                        "unit_price",
                        "cost_code_id",
                    )
                }
            ],
        },
    )
    assert (revised["subtotal"], revised["total_amount"]) == ("500.00", "616.25")
    assert revised["versions"][0]["snapshot_json"]["total_amount"] == "500.00"  # exact string


def test_delivery_ticket_photo_is_attached_as_evidence(
    api: TestClient, world: World, db: Session
) -> None:
    import io

    from app.modules.documents.models import Document

    png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
        b"\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00"
        b"\x00\x00\x00IEND\xaeB`\x82"
    )
    po = sent_po(api, world, qty="10")
    as_user(api, world.other_site)  # another uploader's document cannot be attached by site
    other = api.post(
        f"{API}/documents",
        files={"file": ("other.png", io.BytesIO(png + b"x"), "image/png")},
        data={"document_type": "delivery_ticket", "process": "false"},
    ).json()["document"]
    as_user(api, world.site)
    up = api.post(
        f"{API}/documents",
        files={"file": ("ticket.png", io.BytesIO(png), "image/png")},
        data={"document_type": "delivery_ticket", "process": "false"},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["document"]["id"]
    refused = receive(api, po, "4", source_document_id=other["id"], expect=404)
    assert refused["error"]["code"] == "not_found"
    d = receive(api, po, "4", source_document_id=doc_id)
    assert d["source_document_id"] == doc_id
    doc = db.get_one(Document, doc_id)
    assert doc.related_entity_type == "delivery_record" and str(doc.related_entity_id) == d["id"]
    assert doc.processing_status == "uploaded"  # evidence only: never sent for extraction
