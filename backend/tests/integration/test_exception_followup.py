"""Exception work: assignees, supplier clarification e-mail, history (completion pass;
CLAUDE.md §8.4 and §12.1 steps 14-15)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.extraction.pipeline import SessionScope
from app.modules.audit.models import AuditLog
from app.modules.notifications.models import Communication
from app.modules.vendors.models import Vendor
from app.workers.runner import run_once
from tests.integration.test_approvals import make_ap
from tests.po_helpers import World, as_user, post, receive, sent_po

pytestmark = pytest.mark.db
API = "/api/v1"


def quantity_exception(api: TestClient, w: World, db: Session) -> tuple[dict[str, Any], Any]:
    po = sent_po(api, w)
    as_user(api, w.site)
    receive(api, po, "75")
    ap = make_ap(db, w)
    as_user(api, ap)
    inv = post(
        api,
        "/invoices",
        {
            "invoice_number": "INV-Q-100",
            "vendor_id": w.vendor_id,
            "purchase_order_id": po["id"],
            "total_amount": "12000.00",
            "lines": [
                {
                    "description": "Beam",
                    "quantity": "100",
                    "unit_price": "120.00",
                    "line_total": "12000.00",
                }
            ],
        },
        201,
    )
    exc = next(e for e in inv["exceptions"] if e["exception_type"] == "quantity_variance")
    return exc, ap


def test_assign_only_to_people_who_can_work_exceptions(
    api: TestClient, world: World, db: Session
) -> None:
    exc, ap = quantity_exception(api, world, db)
    people = api.get(f"{API}/exceptions/assignees").json()
    names = {p["full_name"] for p in people}
    assert "Alex AP" in names and "Frank" in names
    assert "Sam Site" not in names and "Morgan PM" not in names
    r = api.post(f"{API}/exceptions/{exc['id']}/assign", json={"user_id": str(world.site.id)})
    assert r.status_code == 409
    done = post(api, f"/exceptions/{exc['id']}/assign", {"user_id": str(ap.id)})
    assert done["status"] == "assigned" and done["assigned_to_name"] == "Alex AP"
    mine = api.get(f"{API}/exceptions?assigned_to=me").json()
    assert [e["id"] for e in mine["items"]] == [exc["id"]]


def test_supplier_clarification_is_drafted_sent_and_recorded(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    vendor = db.get_one(Vendor, world.vendor_id)
    vendor.contact_email, vendor.contact_name = "ar@steel-vendor.example", "Dana"
    db.flush()
    exc, _ap = quantity_exception(api, world, db)
    draft = api.get(f"{API}/exceptions/{exc['id']}/supplier-message").json()
    assert draft["recipient"] == "ar@steel-vendor.example"
    assert "INV-Q-100" in draft["subject"] and "PO-" in draft["subject"]
    assert "Hello Dana" in draft["body"] and "corrected invoice" in draft["body"]
    assert "no AI" in draft["note"]

    body = {"recipient": draft["recipient"], "subject": draft["subject"], "body": draft["body"]}
    bad = api.post(
        f"{API}/exceptions/{exc['id']}/contact-supplier", json={**body, "recipient": "not-an-email"}
    )
    assert bad.status_code == 422
    sent = post(api, f"/exceptions/{exc['id']}/contact-supplier", body)
    assert sent["status"] == "waiting_external"
    post(api, f"/exceptions/{exc['id']}/contact-supplier", body)  # double click
    comms = db.scalars(
        select(Communication).where(Communication.related_entity_id == exc["id"])
    ).all()
    assert len(comms) == 1 and comms[0].status == "queued"
    while run_once(worker_scope) is not None:
        pass
    history = api.get(f"{API}/exceptions/{exc['id']}/communications").json()
    assert [(h["recipient"], h["status"]) for h in history] == [("ar@steel-vendor.example", "sent")]
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "exception.supplier_contacted"))
    # Still blocking: contacting the supplier does not approve anything.
    inv = api.get(f"{API}/invoices/{exc['entity_id']}").json()
    assert inv["status"] == "exception"
    as_user(api, world.site)
    assert api.get(f"{API}/exceptions/{exc['id']}/supplier-message").status_code == 403
