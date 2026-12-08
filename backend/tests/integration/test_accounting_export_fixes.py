"""QA fixes for accounting export (the QA_APPROVALS_ACCOUNTING_REPORTS QA review, ACC-*)."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.extraction.pipeline import SessionScope
from app.modules.accounting.models import IntegrationSyncEvent, MockAccountingBill, SyncStatus
from app.modules.accounting.providers import MockAccountingProvider
from app.modules.audit.models import AuditLog
from app.modules.invoices.models import Invoice, InvoiceLine
from app.workers.models import Job, JobStatus
from tests.integration.test_accounting_export import (
    approved_invoice,
    drain,
    map_all,
    ready_invoice,
)
from tests.integration.test_approvals import clean_invoice, decide
from tests.po_helpers import World, as_user, post

pytestmark = pytest.mark.db
API = "/api/v1"


def remap_vendor(api: TestClient, w: World, ref: str) -> None:
    as_user(api, w.controller)
    r = api.put(
        f"{API}/accounting/mappings/vendors/{w.vendor_id}", json={"external_accounting_id": ref}
    )
    assert r.status_code == 200, r.text


# --- ACC-01 / TRIAGE decision 5 ----------------------------------------------------------------


def test_mapping_change_after_approval_blocks_export_until_other_user_confirms(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = ready_invoice(api, world, db, worker_scope)
    remap_vendor(api, world, "OTHER-VENDOR-9")

    as_user(api, ap)
    r = api.post(f"{API}/invoices/{inv['id']}/export")
    assert r.status_code == 422 and r.json()["error"]["code"] == "accounting_mapping_changed"
    preview = api.get(f"{API}/invoices/{inv['id']}/export-preview").json()
    assert preview["mapping_changed"] is True and preview["can_export"] is False
    assert any("changed after approval" in i for i in preview["issues"])

    # The person who changed the mapping cannot confirm it.
    as_user(api, world.controller)
    own = api.post(
        f"{API}/invoices/{inv['id']}/prepare-export",
        json={"version": inv["version"], "confirm_mapping_changes": True},
    )
    assert own.status_code == 403

    # Without the explicit flag, prepare refuses too.
    as_user(api, ap)
    plain = api.post(f"{API}/invoices/{inv['id']}/prepare-export", json={"version": inv["version"]})
    assert plain.status_code in (409, 422)
    ok = post(
        api,
        f"/invoices/{inv['id']}/prepare-export",
        {"version": inv["version"], "confirm_mapping_changes": True},
    )
    assert ok["invoice_status"] == "ready_for_export" and ok["mapping_changed"] is False
    confirmed = db.scalars(
        select(AuditLog).where(AuditLog.action == "invoice.mapping_change_confirmed")
    ).one()
    assert confirmed.actor_id == ap.id
    assert confirmed.after_json["changes"][0]["changed_by"] == str(world.controller.id)

    post(api, f"/invoices/{inv['id']}/export", expect=202)
    drain(worker_scope, db)
    bill = db.scalars(
        select(MockAccountingBill).where(MockAccountingBill.idempotency_key == f"bill:{inv['id']}")
    ).one()
    assert bill.payload_json["vendor_ref"] == "OTHER-VENDOR-9"


def test_change_before_prepare_needs_confirmation_but_first_mapping_does_not(
    api: TestClient, world: World, db: Session
) -> None:
    inv, ap = approved_invoice(api, world, db)
    map_all(api, world)  # first assignment after approval: normal flow, no confirmation
    as_user(api, ap)
    assert api.get(f"{API}/invoices/{inv['id']}/export-preview").json()["mapping_changed"] is False
    as_user(api, world.controller)
    r = api.put(
        f"{API}/accounting/mappings/cost-codes/{world.cost_code_id}", json={"gl_account": "6100"}
    )
    assert r.status_code == 200
    as_user(api, ap)
    refused = api.post(
        f"{API}/invoices/{inv['id']}/prepare-export", json={"version": inv["version"]}
    )
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "accounting_mapping_changed"
    ok = post(
        api,
        f"/invoices/{inv['id']}/prepare-export",
        {"version": inv["version"], "confirm_mapping_changes": True},
    )
    assert ok["invoice_status"] == "ready_for_export"


# --- ACC-02: CSV header amounts once per bill ---------------------------------------------------


def test_csv_header_amounts_once_per_bill(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = ready_invoice(api, world, db, worker_scope)  # 10 x 120 = 1200
    row = db.get_one(Invoice, uuid.UUID(inv["id"]))
    line = db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == row.id)).one()
    line.quantity, line.line_total = Decimal("5"), Decimal("600.00")
    db.add(
        InvoiceLine(
            organization_id=row.organization_id,
            invoice_id=row.id,
            line_number=2,
            purchase_order_line_id=line.purchase_order_line_id,
            description="Beam (second line)",
            quantity=Decimal("5"),
            unit_of_measure="ea",
            unit_price=Decimal("120"),
            line_total=Decimal("570.00"),
        )
    )
    row.tax_amount, row.shipping_amount = Decimal("30.00"), Decimal("20.00")
    row.total_amount = Decimal("1220.00")
    db.flush()
    as_user(api, world.controller)
    assert api.put(f"{API}/accounting/connection", json={"provider": "csv"}).status_code == 200
    as_user(api, ap)
    text = api.get(f"{API}/accounting/exports.csv").text
    rows = list(csv.DictReader(io.StringIO(text)))
    assert [r["bill_header"] for r in rows] == ["Y", "N"]
    assert sum(Decimal(r["line_amount"]) for r in rows) == Decimal("1170.00")
    for col, expected in (
        ("tax_amount", "30.00"),
        ("shipping_amount", "20.00"),
        ("bill_total", "1220.00"),
    ):
        assert sum(Decimal(r[col] or "0") for r in rows) == Decimal(expected)


# --- ACC-03: manual confirmation references are unique -----------------------------------------


def test_manual_confirm_refuses_reference_of_another_invoice(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    first, ap = ready_invoice(api, world, db, worker_scope)
    as_user(api, world.controller)
    assert api.put(f"{API}/accounting/connection", json={"provider": "csv"}).status_code == 200
    as_user(api, ap)
    post(
        api,
        f"/invoices/{first['id']}/export/manual-confirm",
        {"version": first["version"], "external_reference": "Bill #123 São"},  # looser pattern
    )
    # A second ready invoice.
    second, _ = clean_invoice(api, world, db, qty="11")
    as_user(api, world.pm)
    decide(api, second)
    as_user(api, ap)
    second = api.get(f"{API}/invoices/{second['id']}").json()
    second = post(api, f"/invoices/{second['id']}/prepare-export", {"version": second["version"]})
    current = api.get(f"{API}/invoices/{second['invoice_id']}").json()
    r = api.post(
        f"{API}/invoices/{current['id']}/export/manual-confirm",
        json={"version": current["version"], "external_reference": "bill #123 são"},
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "external_reference_in_use"
    formula = api.post(
        f"{API}/invoices/{current['id']}/export/manual-confirm",
        json={"version": current["version"], "external_reference": "=HYPERLINK(1)"},
    )
    assert formula.status_code == 422


# --- ACC-04: unknown / stuck exports are recoverable --------------------------------------------


class CrashingProvider(MockAccountingProvider):
    def create_bill(
        self, organization_id: uuid.UUID, idempotency_key: str, payload: dict[str, Any]
    ) -> str:
        raise RuntimeError("adapter bug")


def test_unexpected_provider_crash_leaves_event_unknown_not_sending(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = ready_invoice(api, world, db, worker_scope)
    as_user(api, ap)
    post(api, f"/invoices/{inv['id']}/export", expect=202)
    drain(worker_scope, db, CrashingProvider(worker_scope))
    event = db.scalars(select(IntegrationSyncEvent)).one()
    db.refresh(event)
    assert event.status is SyncStatus.UNKNOWN
    preview = api.get(f"{API}/invoices/{inv['id']}/export-preview").json()
    assert preview["event"]["retryable"] is True and preview["event"]["abandonable"] is True


def test_stuck_sending_export_can_be_retried_or_abandoned(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = ready_invoice(api, world, db, worker_scope)
    as_user(api, ap)
    post(api, f"/invoices/{inv['id']}/export", expect=202)
    # Simulate a worker that died mid-attempt and a job that gave up.
    event = db.scalars(select(IntegrationSyncEvent)).one()
    event.status, event.attempt_count = SyncStatus.SENDING, 1
    event.updated_at = datetime.now(UTC) - timedelta(hours=2)
    for job in db.scalars(select(Job).where(Job.job_type == "accounting.export")):
        job.status = JobStatus.FAILED
    db.flush()

    preview = api.get(f"{API}/invoices/{inv['id']}/export-preview").json()
    assert preview["event"]["retryable"] is True and preview["event"]["abandonable"] is True

    # AP cannot abandon (owner/finance only); finance can, with a reason, audited.
    assert (
        api.post(f"{API}/invoices/{inv['id']}/export/abandon", json={"reason": "stuck"}).status_code
        == 403
    )
    as_user(api, world.controller)
    out = post(api, f"/invoices/{inv['id']}/export/abandon", {"reason": "Provider down all day"})
    assert out["event"]["status"] == "failed"
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "accounting.export_abandoned"))
    # Now the method can be switched; nothing in flight any more.
    assert api.put(f"{API}/accounting/connection", json={"provider": "csv"}).status_code == 200
    assert api.put(f"{API}/accounting/connection", json={"provider": "mock"}).status_code == 200

    # And a retry reconciles first, creating exactly one bill.
    as_user(api, ap)
    post(api, f"/invoices/{inv['id']}/export", expect=202)
    drain(worker_scope, db)
    assert api.get(f"{API}/invoices/{inv['id']}").json()["status"] == "exported"
    assert (
        len(
            db.scalars(
                select(MockAccountingBill).where(
                    MockAccountingBill.idempotency_key == f"bill:{inv['id']}"
                )
            ).all()
        )
        == 1
    )


def test_recent_in_flight_export_cannot_be_abandoned(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = ready_invoice(api, world, db, worker_scope)
    as_user(api, ap)
    post(api, f"/invoices/{inv['id']}/export", expect=202)  # queued job
    as_user(api, world.controller)
    r = api.post(f"{API}/invoices/{inv['id']}/export/abandon", json={"reason": "impatient"})
    assert r.status_code == 409
