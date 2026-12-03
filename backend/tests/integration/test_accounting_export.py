"""Phase 8: accounting export (CLAUDE.md §5.1, §9.4, scenario 1 steps 7-10, scenario 9)."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.extraction.pipeline import SessionScope
from app.modules.accounting.models import IntegrationSyncEvent, MockAccountingBill
from app.modules.accounting.providers import FaultInjectingMockProvider
from app.modules.audit.models import AuditLog
from app.modules.notifications.models import Notification
from app.modules.users.models import User
from app.modules.vendors.models import Vendor
from app.workers.models import Job
from app.workers.runner import run_once
from tests.integration.test_approvals import clean_invoice, decide
from tests.po_helpers import World, as_user, post

pytestmark = pytest.mark.db
API = "/api/v1"


def approved_invoice(api: TestClient, w: World, db: Session) -> tuple[dict[str, Any], User]:
    """$1,200 invoice -> project-manager tier -> approved."""
    inv, ap = clean_invoice(api, w, db, qty="10")
    as_user(api, w.pm)
    assert decide(api, inv)["status"] == "approved"
    return api.get(f"{API}/invoices/{inv['id']}").json(), ap


def map_all(api: TestClient, w: World, vendor_ref: str = "QB-V-100") -> None:
    as_user(api, w.controller)
    r = api.put(
        f"{API}/accounting/mappings/vendors/{w.vendor_id}",
        json={"external_accounting_id": vendor_ref},
    )
    assert r.status_code == 200, r.text
    r = api.put(
        f"{API}/accounting/mappings/cost-codes/{w.cost_code_id}", json={"gl_account": "5100"}
    )
    assert r.status_code == 200, r.text


def ready_invoice(
    api: TestClient, w: World, db: Session, scope: SessionScope
) -> tuple[dict[str, Any], User]:
    inv, ap = approved_invoice(api, w, db)
    drain(scope, db)  # deliver approval notification emails so only export jobs remain
    map_all(api, w)
    as_user(api, ap)
    out = post(api, f"/invoices/{inv['id']}/prepare-export", {"version": inv["version"]})
    assert out["invoice_status"] == "ready_for_export"
    return api.get(f"{API}/invoices/{inv['id']}").json(), ap


def drain(scope: SessionScope, db: Session, provider: Any = None) -> list[Job]:
    """Run every job that is due, making retries due immediately (no real waiting)."""
    ran: list[Job] = []
    for _ in range(20):
        for job in db.scalars(select(Job).where(Job.status == "queued")):
            job.run_after = datetime.now(UTC) - timedelta(seconds=1)
        db.flush()
        job = run_once(scope, accounting_provider=provider)
        if job is None:
            return ran
        ran.append(job)
    raise AssertionError("worker did not settle")


def bills(db: Session, inv: dict[str, Any]) -> int:
    return (
        db.scalar(
            select(func.count(MockAccountingBill.id)).where(
                MockAccountingBill.idempotency_key == f"bill:{inv['id']}"
            )
        )
        or 0
    )


def test_clean_invoice_is_exported_once_end_to_end(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = approved_invoice(api, world, db)
    as_user(api, ap)
    preview = api.get(f"{API}/invoices/{inv['id']}/export-preview").json()
    assert preview["can_prepare"] is False and preview["provider"] == "mock"
    assert any("no accounting vendor ID" in i for i in preview["issues"])
    assert any("no GL account" in i for i in preview["issues"])
    r = api.post(f"{API}/invoices/{inv['id']}/prepare-export", json={"version": inv["version"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "accounting_mapping_incomplete"

    # AP cannot change mappings; the controller can, and it is audited.
    r = api.put(
        f"{API}/accounting/mappings/vendors/{world.vendor_id}",
        json={"external_accounting_id": "X"},
    )
    assert r.status_code == 403
    map_all(api, world)
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "accounting.vendor_mapped"))

    as_user(api, ap)
    preview = api.get(f"{API}/invoices/{inv['id']}/export-preview").json()
    assert preview["issues"] == [] and preview["can_prepare"] is True
    payload = preview["payload"]
    assert payload["vendor_ref"] == "QB-V-100" and payload["total_amount"] == "1200.00"
    assert payload["lines"][0]["gl_account"] == "5100"  # cost code inherited from the PO line
    assert payload["idempotency_key"] == f"bill:{inv['id']}"

    # Export before prepare is refused.
    assert api.post(f"{API}/invoices/{inv['id']}/export").status_code == 409
    out = post(api, f"/invoices/{inv['id']}/prepare-export", {"version": inv["version"]})
    assert out["invoice_status"] == "ready_for_export" and out["can_export"] is True

    first = post(api, f"/invoices/{inv['id']}/export", expect=202)
    second = post(api, f"/invoices/{inv['id']}/export", expect=202)  # double click
    assert first["event"]["id"] == second["event"]["id"]
    assert second["event"]["in_progress"] is True and second["can_export"] is False
    assert db.scalar(select(func.count(Job.id)).where(Job.job_type == "accounting.export")) == 1
    # Not exported until the provider confirms.
    assert api.get(f"{API}/invoices/{inv['id']}").json()["status"] == "ready_for_export"

    drain(worker_scope, db)
    done = api.get(f"{API}/invoices/{inv['id']}").json()
    assert done["status"] == "exported"
    assert done["external_accounting_id"].startswith("MOCK-BILL-")
    assert bills(db, inv) == 1
    audit = db.scalars(select(AuditLog).where(AuditLog.action == "invoice.exported")).one()
    assert audit.actor_type == "integration"
    assert audit.after_json["reconciled_existing_bill"] is False

    # Exported invoices are locked and cannot be exported again.
    r = api.patch(
        f"{API}/invoices/{inv['id']}", json={"version": done["version"], "due_date": None}
    )
    assert r.status_code in (409, 422)
    assert api.post(f"{API}/invoices/{inv['id']}/export").status_code == 409
    listing = api.get(f"{API}/accounting/exports").json()
    assert listing["total"] == 1 and listing["items"][0]["status"] == "confirmed"
    assert listing["items"][0]["invoice_number"] == inv["invoice_number"]
    status = api.get(f"{API}/accounting/status").json()
    assert status["connection"]["is_mock"] is True and status["events_by_status"]["confirmed"] == 1


def test_scenario_9_timeout_after_receipt_reconciles_instead_of_duplicating(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, _ = ready_invoice(api, world, db, worker_scope)
    provider = FaultInjectingMockProvider(worker_scope, ["timeout_after_receive"])
    post(api, f"/invoices/{inv['id']}/export", expect=202)

    job = run_once(worker_scope, accounting_provider=provider)
    assert job is not None and job.status == "queued"  # retry scheduled
    event = db.scalars(select(IntegrationSyncEvent)).one()
    assert event.status == "unknown" and event.attempt_count == 1
    assert bills(db, inv) == 1  # the provider DID receive it
    assert api.get(f"{API}/invoices/{inv['id']}").json()["status"] == "ready_for_export"

    drain(worker_scope, db, provider)
    assert provider.create_calls == 1  # never asked to create a second time
    assert provider.find_calls == 1
    assert bills(db, inv) == 1
    db.refresh(event)
    assert event.status == "confirmed" and event.reconciled is True and event.attempt_count == 2
    done = api.get(f"{API}/invoices/{inv['id']}").json()
    assert done["status"] == "exported" and done["external_accounting_id"] == event.external_id
    assert db.scalar(
        select(AuditLog.id).where(AuditLog.action == "accounting.export_attempt_unknown")
    )


def test_timeout_before_receipt_creates_exactly_one_bill(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, _ = ready_invoice(api, world, db, worker_scope)
    provider = FaultInjectingMockProvider(
        worker_scope, ["timeout_before_receive", "timeout_before_receive"]
    )
    post(api, f"/invoices/{inv['id']}/export", expect=202)
    drain(worker_scope, db, provider)
    assert provider.create_calls == 3 and provider.find_calls == 2
    assert bills(db, inv) == 1
    assert api.get(f"{API}/invoices/{inv['id']}").json()["status"] == "exported"


def test_permanent_rejection_is_visible_and_retryable(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = ready_invoice(api, world, db, worker_scope)
    rejecting = FaultInjectingMockProvider(worker_scope, ["reject"])
    post(api, f"/invoices/{inv['id']}/export", expect=202)
    jobs = drain(worker_scope, db, rejecting)
    assert [j.status for j in jobs if j.job_type == "accounting.export"] == [
        "failed"
    ]  # permanent: no automatic retries
    as_user(api, ap)
    preview = api.get(f"{API}/invoices/{inv['id']}/export-preview").json()
    assert preview["invoice_status"] == "ready_for_export"
    assert preview["event"]["status"] == "failed" and preview["event"]["retryable"] is True
    assert "account is closed" in preview["event"]["last_error_safe"]
    assert preview["can_export"] is True
    assert db.scalar(
        select(Notification.id).where(
            Notification.user_id == ap.id, Notification.kind == "export_failed"
        )
    )
    status = api.get(f"{API}/accounting/status").json()
    assert status["connection"]["status"] == "error"

    retried = post(api, f"/invoices/{inv['id']}/export", expect=202)
    assert retried["event"]["id"] == preview["event"]["id"]  # same key, same event
    drain(worker_scope, db, FaultInjectingMockProvider(worker_scope, []))
    assert bills(db, inv) == 1
    assert api.get(f"{API}/invoices/{inv['id']}").json()["status"] == "exported"
    assert api.get(f"{API}/accounting/status").json()["connection"]["status"] == "active"


def test_only_approved_invoices_can_be_prepared_or_exported(
    api: TestClient, world: World, db: Session
) -> None:
    inv, ap = clean_invoice(api, world, db, qty="10")  # pending approval
    map_all(api, world)
    as_user(api, ap)
    r = api.post(f"{API}/invoices/{inv['id']}/prepare-export", json={"version": inv["version"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "export_not_allowed"
    assert api.post(f"{API}/invoices/{inv['id']}/export").status_code == 409
    as_user(api, world.site)  # no accounting permissions at all
    assert api.get(f"{API}/invoices/{inv['id']}/export-preview").status_code == 403
    assert api.get(f"{API}/accounting/status").status_code == 403


def test_mapping_removed_after_prepare_blocks_export(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = ready_invoice(api, world, db, worker_scope)
    as_user(api, world.controller)
    api.put(f"{API}/accounting/mappings/cost-codes/{world.cost_code_id}", json={"gl_account": None})
    as_user(api, ap)
    r = api.post(f"{API}/invoices/{inv['id']}/export")
    assert r.status_code == 422
    assert any("no GL account" in i for i in r.json()["error"]["details"]["issues"])
    assert db.scalar(select(func.count(IntegrationSyncEvent.id))) == 0


def test_csv_mode_download_and_manual_confirmation(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = ready_invoice(api, world, db, worker_scope)
    # Supplier-controlled text must not become a spreadsheet formula.
    vendor = db.get_one(Vendor, world.vendor_id)
    vendor.display_name = '=HYPERLINK("http://evil.example","x")'
    db.flush()

    as_user(api, ap)
    assert api.put(f"{API}/accounting/connection", json={"provider": "csv"}).status_code == 403
    as_user(api, world.controller)
    status = api.put(f"{API}/accounting/connection", json={"provider": "csv"}).json()
    assert status["connection"]["provider"] == "csv"
    assert status["connection"]["push_bills"] is False

    as_user(api, ap)
    assert api.post(f"{API}/invoices/{inv['id']}/export").status_code == 409
    r = api.get(f"{API}/accounting/exports.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 1 and rows[0]["bill_number"] == inv["invoice_number"]
    assert rows[0]["vendor_name"].startswith("'=")
    assert rows[0]["gl_account"] == "5100" and rows[0]["bill_total"] == "1200.00"
    # Downloading does not export anything.
    assert api.get(f"{API}/invoices/{inv['id']}").json()["status"] == "ready_for_export"

    bad = api.post(
        f"{API}/invoices/{inv['id']}/export/manual-confirm",
        json={"version": inv["version"], "external_reference": "=cmd|' /C calc'!A0"},
    )
    assert bad.status_code == 422
    out = post(
        api,
        f"/invoices/{inv['id']}/export/manual-confirm",
        {"version": inv["version"], "external_reference": "BILL-88123"},
    )
    assert out["invoice_status"] == "exported" and out["event"]["external_id"] == "BILL-88123"
    audit = db.scalars(select(AuditLog).where(AuditLog.action == "invoice.exported")).one()
    assert audit.actor_id == ap.id and audit.after_json["manual"] is True
    again = api.get(f"{API}/accounting/exports.csv")
    assert len(list(csv.DictReader(io.StringIO(again.text)))) == 0


def test_provider_cannot_change_while_export_unresolved(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, _ = ready_invoice(api, world, db, worker_scope)
    post(api, f"/invoices/{inv['id']}/export", expect=202)
    run_once(
        worker_scope,
        accounting_provider=FaultInjectingMockProvider(worker_scope, ["timeout_after_receive"]),
    )
    as_user(api, world.controller)
    r = api.put(f"{API}/accounting/connection", json={"provider": "csv"})
    assert r.status_code == 409
    # Manual confirmation is refused in push mode (it could double-book the bill).
    r = api.post(
        f"{API}/invoices/{inv['id']}/export/manual-confirm",
        json={"version": inv["version"], "external_reference": "X-1"},
    )
    assert r.status_code == 409 and "only available for a CSV" in r.json()["error"]["message"]
