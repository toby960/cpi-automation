"""Regression tests for the QA findings in the QA_INVOICES QA review (INV-*) and APR-05."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, update
from sqlalchemy.orm import Session

from app.ai.extraction.pipeline import SessionScope
from app.ai.providers.mock import MockLLMProvider
from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.documents.models import Document, ProcessingStatus
from app.modules.organizations.models import Organization
from app.modules.receiving.models import DeliveryRecord, DeliveryStatus
from app.modules.vendors.models import Vendor, VendorStatus
from app.workers.runner import run_once
from tests.factories import make_member
from tests.integration.test_invoices_matching import (
    ap,
    create_invoice,
    exc_of,
    invoice_body,
    open_types,
)
from tests.pdf_builder import build_pdf
from tests.po_helpers import World, as_user, post, receive, sent_po

pytestmark = pytest.mark.db
API = "/api/v1"


def get(api: TestClient, path: str) -> dict[str, Any]:
    r = api.get(f"{API}{path}")
    assert r.status_code == 200, r.text
    result: dict[str, Any] = r.json()
    return result


def patch(api: TestClient, path: str, body: dict[str, Any], expect: int = 200) -> dict[str, Any]:
    r = api.patch(f"{API}{path}", json=body)
    assert r.status_code == expect, r.text
    result: dict[str, Any] = r.json()
    return result


def line(qty: str, price: str = "120.00") -> dict[str, Any]:
    return {
        "description": "Steel beam W12x26",
        "quantity": qty,
        "unit_price": price,
        "unit_of_measure": "ea",
    }


def po_with_delivery(api: TestClient, w: World, accepted: str = "100") -> dict[str, Any]:
    po = sent_po(api, w, qty="100")
    as_user(api, w.site)
    delivery = receive(api, po, accepted)
    return {**po, "delivery_id": delivery["id"]}


def upload(api: TestClient, lines: list[str], worker_scope: SessionScope) -> dict[str, Any]:
    doc = api.post(
        f"{API}/documents",
        files={"file": ("inv.pdf", build_pdf(lines), "application/pdf")},
        data={"document_type": "invoice"},
    ).json()["document"]
    while run_once(worker_scope, provider=MockLLMProvider()) is not None:
        pass
    return get(api, f"/documents/{doc['id']}")


# --- INV-01: concurrent invoices on one PO are serialized ----------------------------------


def test_inv01_matching_locks_the_po_row_before_billing_checks(
    api: TestClient, world: World, db: Session
) -> None:
    po = po_with_delivery(api, world)
    ap(api, world, db)
    statements: list[str] = []

    def capture(_c: Any, _cur: Any, statement: str, *_a: Any) -> None:
        statements.append(" ".join(statement.split()))

    conn = db.connection()
    event.listen(conn, "before_cursor_execute", capture)
    try:
        create_invoice(api, invoice_body(world, po, "30", number="RACE-1"))
    finally:
        event.remove(conn, "before_cursor_execute", capture)
    po_lock = next(
        i
        for i, s in enumerate(statements)
        if s.startswith("SELECT") and "FROM purchase_orders" in s and "FOR UPDATE" in s
    )
    insert = next(i for i, s in enumerate(statements) if s.startswith("INSERT INTO invoices"))
    billed = next(
        i
        for i, s in enumerate(statements)
        if "FROM invoice_line_items JOIN invoices" in s and "purchase_order_id" in s
    )
    # The PO is locked before the invoice row exists (so receipt order == lock order)
    # and before previously billed quantities are read.
    assert po_lock < insert < billed


# --- INV-02: editing an earlier invoice re-checks later ones --------------------------------


def test_inv02_raising_an_earlier_invoice_flags_the_later_one(
    api: TestClient, world: World, db: Session
) -> None:
    po = po_with_delivery(api, world)
    ap(api, world, db)
    a = create_invoice(api, invoice_body(world, po, "50", number="A-1"))
    b = create_invoice(api, invoice_body(world, po, "50", number="B-1"))
    assert a["status"] == b["status"] == "pending_approval"
    a = patch(
        api,
        f"/invoices/{a['id']}",
        {"version": a["version"], "total_amount": "12000.00", "lines": [line("100")]},
    )
    b = get(api, f"/invoices/{b['id']}")
    assert b["status"] == "exception"
    assert "quantity_variance" in open_types(b)
    assert b["approval"]["status"] == "cancelled"
    # Rejecting the larger invoice frees the quantity again: B is re-checked and clean.
    post(api, f"/invoices/{a['id']}/reject", {"version": a["version"], "reason": "wrong qty"})
    b = get(api, f"/invoices/{b['id']}")
    assert b["status"] == "pending_approval" and open_types(b) == []


def test_inv02_approved_later_invoice_counts_as_billed(
    api: TestClient, world: World, db: Session
) -> None:
    po = po_with_delivery(api, world)
    ap(api, world, db)
    a = create_invoice(api, invoice_body(world, po, "50", number="A-2"))
    b = create_invoice(api, invoice_body(world, po, "50", number="B-2"))
    for user in (world.pm, world.controller):  # 6,000.00: PM + controller
        as_user(api, user)
        post(api, f"/invoices/{b['id']}/approve", {"decision": "approve"})
    assert get(api, f"/invoices/{b['id']}")["status"] == "approved"
    ap(api, world, db)
    a = patch(
        api,
        f"/invoices/{a['id']}",
        {"version": a["version"], "total_amount": "12000.00", "lines": [line("100")]},
    )
    assert "quantity_variance" in open_types(a)  # B is a committed claim even though later


# --- INV-03: delivery reversal / dispute after matching -------------------------------------


def test_inv03_reversal_rematches_and_cancels_approval(
    api: TestClient, world: World, db: Session
) -> None:
    po = po_with_delivery(api, world)
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "100"))
    assert inv["status"] == "pending_approval"
    as_user(api, world.procurement)
    post(api, f"/deliveries/{po['delivery_id']}/reverse", {"reason": "qa reversal"})
    inv = get(api, f"/invoices/{inv['id']}")
    assert inv["status"] == "exception"
    assert "missing_delivery" in open_types(inv)
    assert inv["approval"]["status"] == "cancelled"
    as_user(api, world.pm)
    r = api.post(f"{API}/invoices/{inv['id']}/approve", json={"decision": "approve"})
    assert r.status_code == 409


def test_inv03_dispute_rematches_open_invoices(api: TestClient, world: World, db: Session) -> None:
    po = po_with_delivery(api, world)
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "100"))
    as_user(api, world.procurement)
    post(api, f"/deliveries/{po['delivery_id']}/dispute", {"reason": "damaged on arrival"})
    ap(api, world, db)
    inv = get(api, f"/invoices/{inv['id']}")
    assert inv["status"] == "exception" and "missing_delivery" in open_types(inv)


def test_inv03_final_approval_revalidates_current_facts(
    api: TestClient, world: World, db: Session
) -> None:
    """Even if receiving changed without the hook, approval re-checks the match."""
    po = po_with_delivery(api, world)
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "40"))  # 4,800.00: PM only
    db.execute(
        update(DeliveryRecord)
        .where(DeliveryRecord.id == uuid.UUID(po["delivery_id"]))
        .values(status=DeliveryStatus.REVERSED)
    )
    db.flush()
    as_user(api, world.pm)
    # Generic approvals endpoint (no invoice pre-check): the final step refuses.
    r = api.post(f"{API}/approvals/{inv['approval']['id']}/decision", json={"decision": "approve"})
    assert r.status_code == 409, r.text
    assert "no longer passes matching" in r.json()["error"]["message"]
    # Invoice endpoint: re-checks, records the exception and cancels the request.
    r = api.post(f"{API}/invoices/{inv['id']}/approve", json={"decision": "approve"})
    assert r.status_code == 409
    inv = get(api, f"/invoices/{inv['id']}")
    assert inv["status"] == "exception" and inv["approval"]["status"] == "cancelled"


# --- INV-04: incomplete extraction is never a dead end ---------------------------------------


NO_NUMBER = [
    "INVOICE",
    "Vendor: Vendor V-STEEL",
    "Invoice Date: 2026-12-01",
    "Currency: USD",
    "Line: Steel beam W12x26 | 10 | ea | 120.00 | 1200.00",
    "Subtotal: 1200.00",
    "Total: 1200.00",
]


def test_inv04_accept_requires_invoice_number_and_lines(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    ap(api, world, db)
    doc = upload(api, NO_NUMBER, worker_scope)
    ext = doc["latest_extraction"]
    assert doc["processing_status"] == "needs_review"
    r = api.post(
        f"{API}/documents/{doc['id']}/review",
        json={"base_extraction_id": ext["id"], "decision": "accept", "data": ext["extracted_json"]},
    )
    assert r.status_code == 422 and "invoice_number" in r.json()["error"]["message"]
    no_lines = {**ext["extracted_json"], "invoice_number": "N-1", "line_items": []}
    r = api.post(
        f"{API}/documents/{doc['id']}/review",
        json={"base_extraction_id": ext["id"], "decision": "accept", "data": no_lines},
    )
    assert r.status_code == 422 and "line_items" in r.json()["error"]["message"]


def test_inv04_completed_document_without_invoice_can_be_reviewed_again(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    ap(api, world, db)
    doc = upload(api, NO_NUMBER, worker_scope)
    # Simulate a document accepted before this fix: completed, no invoice created.
    db.execute(
        update(Document)
        .where(Document.id == uuid.UUID(doc["id"]))
        .values(processing_status=ProcessingStatus.COMPLETED)
    )
    db.flush()
    doc = get(api, f"/documents/{doc['id']}")
    assert doc["can_rereview"] is True and doc["related_entity_id"] is None
    fixed = {**doc["latest_extraction"]["extracted_json"], "invoice_number": "N-2"}
    doc = post(
        api,
        f"/documents/{doc['id']}/review",
        {"base_extraction_id": doc["latest_extraction"]["id"], "decision": "accept", "data": fixed},
    )
    assert doc["processing_status"] == "completed"
    inv = post(api, "/invoices/from-document", {"document_id": doc["id"]}, 201)
    assert inv["invoice_number"] == "N-2"
    doc = get(api, f"/documents/{doc['id']}")
    assert doc["related_entity_type"] == "invoice" and doc["can_rereview"] is False
    assert api.post(f"{API}/documents/{doc['id']}/process").status_code == 409


def test_inv04_manual_invoice_can_be_linked_to_document(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    ap(api, world, db)
    doc = upload(api, NO_NUMBER, worker_scope)
    body = {**invoice_body(world, None, "10", number="MAN-1"), "source_document_id": doc["id"]}
    inv = create_invoice(api, body)
    assert inv["source_document_id"] == doc["id"]
    assert get(api, f"/documents/{doc['id']}")["related_entity_id"] == inv["id"]
    again = api.post(f"{API}/invoices", json={**body, "invoice_number": "MAN-2"})
    assert again.status_code == 409


def test_inv04_reprocess_allowed_for_unused_completed_document(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    ap(api, world, db)
    doc = upload(api, NO_NUMBER, worker_scope)
    db.execute(
        update(Document)
        .where(Document.id == uuid.UUID(doc["id"]))
        .values(processing_status=ProcessingStatus.COMPLETED)
    )
    db.flush()
    assert api.post(f"{API}/documents/{doc['id']}/process").status_code == 202


# --- INV-05 / INV-06 -------------------------------------------------------------------------


def test_inv05_invoice_on_closed_po_is_flagged(api: TestClient, world: World, db: Session) -> None:
    po = po_with_delivery(api, world)
    as_user(api, world.procurement)
    current = get(api, f"/purchase-orders/{po['id']}")
    post(
        api,
        f"/purchase-orders/{po['id']}/close",
        {"version": current["version"], "reason": "job finished"},
    )
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "10"))
    assert "po_invalid" in open_types(inv)


def test_inv06_disputed_delivery_does_not_support_billing(
    api: TestClient, world: World, db: Session
) -> None:
    po = po_with_delivery(api, world)
    as_user(api, world.procurement)
    post(api, f"/deliveries/{po['delivery_id']}/dispute", {"reason": "qa dispute"})
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "100"))
    assert inv["status"] == "exception" and "missing_delivery" in open_types(inv)


# --- INV-08 / INV-09: header/PO corrections with before/after audit --------------------------


def test_inv08_po_can_be_cleared_and_lines_are_unlinked(
    api: TestClient, world: World, db: Session
) -> None:
    po = po_with_delivery(api, world)
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "10"))
    assert inv["lines"][0]["purchase_order_line_id"]
    inv = patch(
        api, f"/invoices/{inv['id']}", {"version": inv["version"], "purchase_order_id": None}
    )
    assert inv["purchase_order_id"] is None and inv["project_id"] is None
    assert inv["lines"][0]["purchase_order_line_id"] is None
    assert "missing_po" in open_types(inv)
    inv = patch(
        api,
        f"/invoices/{inv['id']}",
        {"version": inv["version"], "purchase_order_id": po["id"], "invoice_date": "2026-12-02"},
    )
    assert inv["purchase_order_id"] == po["id"] and inv["status"] == "pending_approval"


def test_inv08_non_org_currency_refused(api: TestClient, world: World, db: Session) -> None:
    po = po_with_delivery(api, world)
    ap(api, world, db)
    r = api.post(f"{API}/invoices", json={**invoice_body(world, po, "10"), "currency": "EUR"})
    assert r.status_code == 422 and "EUR" in r.json()["error"]["message"]
    inv = create_invoice(api, invoice_body(world, po, "10"))
    r = api.patch(
        f"{API}/invoices/{inv['id']}", json={"version": inv["version"], "currency": "EUR"}
    )
    assert r.status_code == 422


def test_inv09_line_corrections_are_audited_with_before_and_after(
    api: TestClient, world: World, db: Session
) -> None:
    po = po_with_delivery(api, world)
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "10"))
    patch(
        api,
        f"/invoices/{inv['id']}",
        {"version": inv["version"], "total_amount": "1440.00", "lines": [line("12")]},
    )
    entry = db.scalars(
        select(AuditLog).where(
            AuditLog.entity_id == uuid.UUID(inv["id"]), AuditLog.action == "invoice.corrected"
        )
    ).one()
    before, after = entry.before_json or {}, entry.after_json or {}
    assert before["lines"][0]["quantity"] == "10.0000"
    assert after["lines"][0]["quantity"] == "12.0000"
    assert before["total_amount"] == "1200.00"
    assert before["lines"][0]["purchase_order_line_id"]  # mapping change visible


# --- INV-10 / INV-14: exception queue -------------------------------------------------------


def test_inv10_sort_nulls_last_and_severity_by_rank(
    api: TestClient, world: World, db: Session
) -> None:
    po = po_with_delivery(api, world, accepted="10")
    ap(api, world, db)
    # quantity_variance (high, amount) + uom_mismatch (medium, no amount)
    body = invoice_body(world, po, "20")
    body["lines"][0]["unit_of_measure"] = "box"
    create_invoice(api, body)
    items = get(api, "/exceptions?sort=-amount_at_risk")["items"]
    amounts = [i["amount_at_risk"] for i in items]
    assert amounts[0] is not None and amounts[-1] is None
    ranks = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
    sev = [ranks[i["severity"]] for i in get(api, "/exceptions?sort=-severity")["items"]]
    assert sev == sorted(sev, reverse=True) and len(set(sev)) > 1
    assert api.get(f"{API}/exceptions?sort=title").status_code == 422


def test_inv14_assign_keeps_waiting_status(api: TestClient, world: World, db: Session) -> None:
    po = po_with_delivery(api, world, accepted="10")
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "20"))
    exc = exc_of(inv, "quantity_variance")
    post(api, f"/exceptions/{exc['id']}/waiting", {"note": "asked supplier"})
    out = post(api, f"/exceptions/{exc['id']}/assign", {"user_id": str(world.controller.id)})
    assert out["status"] == "waiting_external"
    out = post(api, f"/exceptions/{exc['id']}/assign", {"user_id": None})
    assert out["status"] == "waiting_external"


# --- INV-17 / INV-18 / INV-19 ----------------------------------------------------------------


def test_inv17_credit_notes_zero_and_date_order_are_refused(
    api: TestClient, world: World, db: Session
) -> None:
    po = po_with_delivery(api, world)
    ap(api, world, db)
    r = api.post(f"{API}/invoices", json=invoice_body(world, po, "-10"))
    assert r.status_code == 422 and "credit notes" in r.json()["error"]["message"].lower()
    r = api.post(f"{API}/invoices", json={**invoice_body(world, po, "0"), "total_amount": "0.00"})
    assert r.status_code == 422
    body = {**invoice_body(world, po, "10"), "due_date": "2026-11-01"}
    assert api.post(f"{API}/invoices", json=body).status_code == 422
    inv = create_invoice(api, invoice_body(world, po, "10"))
    r = api.patch(
        f"{API}/invoices/{inv['id']}", json={"version": inv["version"], "total_amount": "-80.00"}
    )
    assert r.status_code == 422


def test_inv18_duplicates_with_leading_zeros_and_unknown_vendor(
    api: TestClient, world: World, db: Session
) -> None:
    ap(api, world, db)
    create_invoice(api, invoice_body(world, None, "1", number="INV-D-1"))
    dup = create_invoice(api, invoice_body(world, None, "1", number="INV-D-01"))
    assert "duplicate_invoice" in open_types(dup)
    unknown = {**invoice_body(world, None, "1", number="U-7"), "vendor_id": None}
    first = create_invoice(api, unknown)
    second = create_invoice(api, unknown)
    assert "duplicate_invoice" not in open_types(first)
    # Manual invoices without a vendor have no extracted name either: nothing to compare.
    assert "duplicate_invoice" not in open_types(second)


def test_inv18_unknown_vendor_duplicate_by_extracted_name(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    ap(api, world, db)
    lines = [
        "INVOICE",
        "Vendor: Nobody We Know Supply",
        "Invoice Number: UNK-001",
        "Invoice Date: 2026-12-01",
        "Currency: USD",
        "Line: Gravel | 1 | ton | 50.00 | 50.00",
        "Subtotal: 50.00",
        "Total: 50.00",
    ]
    ids = []
    for variant in ("UNK-001", "UNK-1"):
        doc = upload(api, [ln.replace("UNK-001", variant) for ln in lines], worker_scope)
        ext = doc["latest_extraction"]
        post(
            api,
            f"/documents/{doc['id']}/review",
            {"base_extraction_id": ext["id"], "decision": "accept", "data": ext["extracted_json"]},
        )
        ids.append(post(api, "/invoices/from-document", {"document_id": doc["id"]}, 201)["id"])
    second = get(api, f"/invoices/{ids[1]}")
    assert second["vendor_id"] is None
    assert "duplicate_invoice" in open_types(second)


def test_inv19_suspended_vendor_is_flagged(api: TestClient, world: World, db: Session) -> None:
    ap(api, world, db)
    db.execute(
        update(Vendor)
        .where(Vendor.id == uuid.UUID(world.vendor_id))
        .values(status=VendorStatus.SUSPENDED)
    )
    db.flush()
    inv = create_invoice(api, invoice_body(world, None, "1", number="SUS-1"))
    assert "vendor_inactive" in open_types(inv)


# --- INV-22: supplier messages ---------------------------------------------------------------


def test_inv22_supplier_message_rules(api: TestClient, world: World, db: Session) -> None:
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, None, "1", number="NOPO-1"))
    exc = exc_of(inv, "missing_po")
    assert exc["supplier_contact_allowed"] is True
    draft = get(api, f"/exceptions/{exc['id']}/supplier-message")
    assert "guessed" not in draft["body"]
    r = api.post(
        f"{API}/exceptions/{exc['id']}/contact-supplier",
        json={
            "recipient": "ap@vendor.example",
            "subject": "Hi\r\nBcc: evil@x.example",
            "body": "Please tell us the PO number.",
        },
    )
    assert r.status_code == 422
    # Internal problem: not offered to the supplier.
    as_user(api, world.procurement)
    po = sent_po(api, world)
    current = get(api, f"/purchase-orders/{po['id']}")
    post(
        api, f"/purchase-orders/{po['id']}/close", {"version": current["version"], "reason": "x x"}
    )
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, po, "1", number="CLOSED-1"))
    internal = exc_of(inv, "po_invalid")
    assert internal["supplier_contact_allowed"] is False
    assert api.get(f"{API}/exceptions/{internal['id']}/supplier-message").status_code == 422


# --- APR-05 ----------------------------------------------------------------------------------


def test_apr05_non_po_confirmer_cannot_approve(api: TestClient, world: World, db: Session) -> None:
    ap(api, world, db)
    inv = create_invoice(api, invoice_body(world, None, "1", price="100.00", number="NPO-9"))
    exc = exc_of(inv, "missing_po")
    as_user(api, world.controller)
    post(
        api,
        f"/exceptions/{exc['id']}/resolve",
        {"resolution_code": "non_po_confirmed", "notes": "emergency repair"},
    )
    r = api.post(f"{API}/invoices/{inv['id']}/approve", json={"decision": "approve"})
    assert r.status_code == 403
    org = db.get_one(Organization, world.project.organization_id)
    other = make_member(db, org, Role.FINANCE_CONTROLLER, full_name="Fiona Finance")
    as_user(api, other)
    assert post(api, f"/invoices/{inv['id']}/approve", {"decision": "approve"})["status"] == (
        "approved"
    )


# --- INV-11 (domain part): values beyond the column ranges are a 422, never a 500 -----------


def test_inv11_oversized_values_are_rejected(api: TestClient, world: World, db: Session) -> None:
    ap(api, world, db)
    body = invoice_body(world, None, "1", number="BIG-1")
    body["lines"][0].update(quantity="99999999999999", line_total=None)
    assert api.post(f"{API}/invoices", json=body).status_code == 422
    body = invoice_body(world, None, "1", number="BIG-2", total="10000000000000000.00")
    assert api.post(f"{API}/invoices", json=body).status_code == 422
