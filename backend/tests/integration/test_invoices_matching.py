"""CLAUDE.md §11.3 scenarios 1-6 through the API, plus exception authority rules."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.ai.extraction.pipeline import SessionScope
from app.ai.providers.mock import MockLLMProvider
from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.organizations.models import Organization
from app.workers.runner import run_once
from tests.factories import make_member
from tests.pdf_builder import build_pdf
from tests.po_helpers import World, as_user, post, receive, sent_po

pytestmark = pytest.mark.db
API = "/api/v1"


def invoice_body(
    w: World,
    po: dict[str, Any] | None,
    qty: str,
    price: str = "120.00",
    number: str = "INV-2026-1048",
    total: str | None = None,
) -> dict[str, Any]:
    line_total = f"{float(qty) * float(price):.2f}"  # test fixture convenience only
    return {
        "invoice_number": number,
        "vendor_id": w.vendor_id,
        "purchase_order_id": po["id"] if po else None,
        "invoice_date": "2026-12-01",
        "total_amount": total or line_total,
        "lines": [
            {
                "description": "Steel beam W12x26",
                "quantity": qty,
                "unit_price": price,
                "unit_of_measure": "ea",
                "line_total": line_total,
            }
        ],
    }


def ap(api: TestClient, w: World, db: Session) -> TestClient:
    org = db.get_one(Organization, w.project.organization_id)
    return as_user(api, make_member(db, org, Role.AP_SPECIALIST, full_name="Alex AP"))


def create_invoice(api: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    return post(api, "/invoices", body, 201)


def exc_of(inv: dict[str, Any], type_: str) -> dict[str, Any]:
    return next(e for e in inv["exceptions"] if e["exception_type"] == type_)


def open_types(inv: dict[str, Any]) -> list[str]:
    return sorted(
        e["exception_type"]
        for e in inv["exceptions"]
        if e["status"] in ("open", "assigned", "waiting_external")
    )


# --- Scenario 1: clean invoice through document extraction -----------------------------------


def test_scenario_1_clean_invoice_from_document(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    po = sent_po(api, world, qty="100")
    as_user(api, world.site)
    receive(api, po, "100")
    ap(api, world, db)
    pdf = build_pdf(
        [
            "INVOICE",
            "Vendor: Vendor V-STEEL",
            "Invoice Number: INV-77",
            "Invoice Date: 2026-12-01",
            f"PO Number: {po['po_number']}",
            "Currency: USD",
            "Line: Steel beam W12x26 | 100 | ea | 120.00 | 12000.00",
            "Subtotal: 12000.00",
            "Tax: 0.00",
            "Total: 12000.00",
        ]
    )
    doc = api.post(
        f"{API}/documents",
        files={"file": ("inv.pdf", pdf, "application/pdf")},
        data={"document_type": "invoice"},
    ).json()["document"]
    # Drain the queue: earlier steps also queued notification emails.
    while run_once(worker_scope, provider=MockLLMProvider()) is not None:
        pass
    inv = post(api, "/invoices/from-document", {"document_id": doc["id"]}, 201)

    assert inv["status"] == "pending_approval"
    assert inv["vendor_id"] == world.vendor_id  # exact normalized name match
    assert inv["purchase_order_id"] == po["id"]  # exact PO number match
    assert inv["match"]["match_type"] == "three_way" and inv["match"]["status"] == "matched"
    assert inv["lines"][0]["po_line_number"] == 1
    assert inv["exceptions"] == []
    again = api.post(f"{API}/invoices/from-document", json={"document_id": doc["id"]})
    assert again.status_code == 409  # one invoice per document

    actions = db.scalars(
        select(AuditLog.action).where(AuditLog.entity_id == inv["id"]).order_by(AuditLog.created_at)
    ).all()
    # Same transaction -> same timestamp, so check membership rather than order.
    assert {"invoice.created", "invoice.matched", "approval.requested"} <= set(actions)


# --- Scenario 2: partial delivery ---------------------------------------------------------------


def test_scenario_2_partial_deliveries_invoice_75(
    api: TestClient, world: World, db: Session
) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "40")
    receive(api, po, "35")
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "75"))
    assert inv["status"] == "pending_approval"
    line = inv["match"]["line_results"][0]
    assert (line["accepted"], line["cumulative_billed"], line["quantity_variance"]) == (
        "75.0000",
        "75.0000",
        "0.0000",
    )
    po_after = api.get(f"{API}/purchase-orders/{po['id']}").json()
    assert po_after["lines"][0]["quantity_remaining"] == "25.0000"

    # A second invoice for 25 more, before the rest arrives, is cumulative overbilling.
    second = create_invoice(api, invoice_body(world, po, "25", number="INV-2026-1049"))
    assert open_types(second) == ["quantity_variance"]
    assert exc_of(second, "quantity_variance")["evidence_json"]["previously_billed"] == "75.0000"


# --- Scenario 3: quantity mismatch, then the remaining delivery arrives --------------------------


def test_scenario_3_quantity_mismatch_resolved_by_delivery(
    api: TestClient, world: World, db: Session
) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "75")
    client = ap(api, world, db)
    inv = create_invoice(client, invoice_body(world, po, "100"))
    assert inv["status"] == "exception"
    exc = exc_of(inv, "quantity_variance")
    assert exc["evidence_json"]["variance"] == "25.0000"
    assert exc["amount_at_risk"] == "3000.00"

    # AP cannot accept a quantity variance (financial fact) -> 403, attempt audited.
    denied = client.post(
        f"{API}/exceptions/{exc['id']}/resolve",
        json={"resolution_code": "variance_accepted", "notes": "looks fine"},
    )
    assert denied.status_code == 403
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "exception.resolution_denied"))
    assert (
        client.post(
            f"{API}/exceptions/{exc['id']}/waiting",
            json={"note": "Asked site about the remaining 25"},
        ).status_code
        == 200
    )

    # The site confirms the last 25 beams arrived; AP re-runs matching.
    as_user(api, world.site)
    receive(api, po, "25")
    client = ap(api, world, db)
    inv = api.get(f"{API}/invoices/{inv['id']}").json()
    rematched = post(api, f"/invoices/{inv['id']}/match", {"version": inv["version"]})
    assert rematched["status"] == "pending_approval"
    cleared = exc_of(rematched, "quantity_variance")
    assert (cleared["status"], cleared["resolution_code"]) == ("resolved", "cleared_by_rematch")


# --- Scenario 4: price variance -----------------------------------------------------------------


def test_scenario_4_price_variance_accepted_by_controller(
    api: TestClient, world: World, db: Session
) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "75")
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "75", price="126.00"))
    assert open_types(inv) == ["price_variance"]
    exc = exc_of(inv, "price_variance")
    assert exc["evidence_json"]["variance_pct"] == "5.00"
    assert "variance_accepted" not in exc["allowed_resolutions"]  # AP view

    as_user(api, world.controller)
    view = api.get(f"{API}/exceptions/{exc['id']}").json()
    assert "variance_accepted" in view["allowed_resolutions"]
    post(
        api,
        f"/exceptions/{exc['id']}/resolve",
        {"resolution_code": "variance_accepted", "notes": "Steel surcharge agreed (fictional)"},
    )
    inv = api.get(f"{API}/invoices/{inv['id']}").json()
    assert inv["status"] == "pending_approval"
    assert inv["match"]["status"] == "manually_approved"

    # Re-running the match with the same numbers does not resurrect the exception...
    rematched = post(api, f"/invoices/{inv['id']}/match", {"version": inv["version"]})
    assert rematched["status"] == "pending_approval" and open_types(rematched) == []
    # ...but a different price is a new problem that needs a new decision.
    ap(api, world, db)
    line = rematched["lines"][0]
    changed = api.patch(
        f"{API}/invoices/{inv['id']}",
        json={
            "version": rematched["version"],
            "total_amount": "9562.50",
            "lines": [
                {
                    "description": line["description"],
                    "quantity": "75",
                    "unit_price": "127.50",
                    "unit_of_measure": "ea",
                    "line_total": "9562.50",
                }
            ],
        },
    )
    assert changed.status_code == 200, changed.text
    assert open_types(changed.json()) == ["price_variance"]


def test_admin_cannot_accept_financial_variance(api: TestClient, world: World, db: Session) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "75")
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "75", price="130.00"))
    org = db.get_one(Organization, world.project.organization_id)
    as_user(api, make_member(db, org, Role.ADMIN))
    r = api.post(
        f"{API}/exceptions/{exc_of(inv, 'price_variance')['id']}/resolve",
        json={"resolution_code": "variance_accepted", "notes": "admin override"},
    )
    assert r.status_code == 403


# --- Scenario 5: duplicate ----------------------------------------------------------------------


def test_scenario_5_duplicate_detected_and_confirmed(
    api: TestClient, world: World, db: Session
) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "75")
    ap(api, world, db)
    first = create_invoice(api, invoice_body(world, po, "75", number="INV-2026-1048"))
    dup = create_invoice(api, invoice_body(world, po, "75", number="inv 2026/1048"))
    assert "duplicate_invoice" in open_types(dup)
    exc = exc_of(dup, "duplicate_invoice")
    post(
        api,
        f"/exceptions/{exc['id']}/resolve",
        {"resolution_code": "duplicate_confirmed", "notes": "Same PDF emailed twice"},
    )
    dup = api.get(f"{API}/invoices/{dup['id']}").json()
    assert dup["status"] == "rejected" and dup["duplicate_of_invoice_id"] == first["id"]
    assert open_types(dup) == []  # remaining exceptions closed with the invoice
    assert api.get(f"{API}/invoices/{first['id']}").json()["status"] == "pending_approval"
    # Nothing was deleted.
    assert api.get(f"{API}/invoices", params={"q": "1048"}).json()["total"] == 2


def test_corrected_invoice_reusing_number_after_rejection(
    api: TestClient, world: World, db: Session
) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "75")
    ap(api, world, db)
    wrong = create_invoice(api, invoice_body(world, po, "100"))
    post(
        api,
        f"/invoices/{wrong['id']}/reject",
        {"version": wrong["version"], "reason": "Supplier will send a corrected invoice"},
    )
    corrected = create_invoice(api, invoice_body(world, po, "75"))  # same number
    assert corrected["status"] == "pending_approval" and open_types(corrected) == []


# --- Scenario 6: missing PO ---------------------------------------------------------------------


def test_scenario_6_missing_po_not_guessed(api: TestClient, world: World, db: Session) -> None:
    client = ap(api, world, db)
    inv = create_invoice(client, invoice_body(world, None, "3", price="85.00"))
    assert inv["purchase_order_id"] is None
    assert inv["match"]["match_type"] == "non_po"
    assert open_types(inv) == ["missing_po"]
    exc = exc_of(inv, "missing_po")
    r = client.post(
        f"{API}/exceptions/{exc['id']}/resolve",
        json={"resolution_code": "non_po_confirmed", "notes": "Emergency repair"},
    )
    assert r.status_code == 403
    as_user(api, world.controller)
    post(
        api,
        f"/exceptions/{exc['id']}/resolve",
        {"resolution_code": "non_po_confirmed", "notes": "Emergency repair, no PO (fictional)"},
    )
    inv = api.get(f"{API}/invoices/{inv['id']}").json()
    assert inv["status"] == "pending_approval" and inv["non_po_confirmed"] is True


# --- Corrections, permissions, immutability -----------------------------------------------------


def test_correcting_vendor_rematches_and_is_audited(
    api: TestClient, world: World, db: Session
) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "75")
    ap(api, world, db)
    body = invoice_body(world, po, "75")
    body["vendor_id"] = None
    inv = create_invoice(api, body)
    assert "unknown_vendor" in open_types(inv)
    fixed = api.patch(
        f"{API}/invoices/{inv['id']}",
        json={"version": inv["version"], "vendor_id": world.vendor_id},
    ).json()
    assert fixed["status"] == "pending_approval"
    assert db.scalar(
        select(AuditLog.id).where(
            AuditLog.action == "invoice.corrected", AuditLog.entity_id == inv["id"]
        )
    )


def test_invoice_visibility_by_role(api: TestClient, world: World, db: Session) -> None:
    po = sent_po(api, world)
    as_user(api, world.site)
    receive(api, po, "75")
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "75"))
    as_user(api, world.pm)  # manages the project
    assert api.get(f"{API}/invoices/{inv['id']}").status_code == 200
    assert api.post(f"{API}/invoices", json=invoice_body(world, po, "1")).status_code == 403
    as_user(api, world.site)
    assert api.get(f"{API}/invoices").status_code == 403


def test_match_history_is_append_only(api: TestClient, world: World, db: Session) -> None:
    po = sent_po(api, world)
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "1"))
    post(api, f"/invoices/{inv['id']}/match", {"version": inv["version"]})
    count = db.scalar(
        text("SELECT count(*) FROM invoice_matches WHERE invoice_id = :i"), {"i": inv["id"]}
    )
    assert count == 2
    with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
        db.execute(text("UPDATE invoice_matches SET status = 'matched'"))
