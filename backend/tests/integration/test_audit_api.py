"""Audit trail is readable in the product (CLAUDE.md §8.1, §8.3, §11.3 scenario 1 step 10)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai.extraction.pipeline import SessionScope
from tests.integration.test_accounting_export import drain, ready_invoice
from tests.po_helpers import World, as_user, post

pytestmark = pytest.mark.db
API = "/api/v1"


def test_invoice_timeline_shows_the_whole_lifecycle(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = ready_invoice(api, world, db, worker_scope)
    post(api, f"/invoices/{inv['id']}/export", expect=202)
    drain(worker_scope, db)
    as_user(api, ap)  # AP has invoices:read but not audit:read
    timeline = api.get(f"{API}/invoices/{inv['id']}/timeline").json()
    actions = [e["action"] for e in timeline]
    for expected in (
        "invoice.created",
        "approval.requested",
        "invoice.approved",
        "invoice.ready_for_export",
        "accounting.export_requested",
        "invoice.exported",
    ):
        assert expected in actions, (expected, actions)
    assert actions.index("invoice.approved") < actions.index("invoice.exported")  # oldest first
    approved = next(e for e in timeline if e["action"] == "invoice.approved")
    assert approved["actor_name"] == "Morgan PM" and approved["actor_type"] == "user"
    exported = next(e for e in timeline if e["action"] == "invoice.exported")
    assert exported["actor_type"] == "integration" and exported["after"]["external_accounting_id"]
    assert api.get(f"{API}/audit-logs").status_code == 403

    as_user(api, world.controller)  # finance holds audit:read
    page = api.get(f"{API}/audit-logs?action=invoice.&entity_id={inv['id']}").json()
    assert page["total"] >= 3 and all(e["action"].startswith("invoice.") for e in page["items"])
    assert page["items"][0]["created_at"] >= page["items"][-1]["created_at"]  # newest first


def test_po_timeline_includes_deliveries_and_scope(
    api: TestClient, world: World, db: Session
) -> None:
    from tests.po_helpers import receive, sent_po

    po = sent_po(api, world, qty="10")
    as_user(api, world.site)
    receive(api, po, "4")
    actions = [e["action"] for e in api.get(f"{API}/purchase-orders/{po['id']}/timeline").json()]
    assert "purchase_order.sent" in actions
    assert any(a.startswith("delivery.") for a in actions)
    as_user(api, world.other_site)  # not assigned to the project
    assert api.get(f"{API}/purchase-orders/{po['id']}/timeline").status_code == 404
