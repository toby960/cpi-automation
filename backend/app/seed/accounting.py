"""Demo accounting state (Phase 8), built through the real services so the audit trail
is genuine. Idempotent. All references are fictional mock-provider values.

* Vendor and cost-code mappings (31-000 is left unmapped on purpose, to show the gap).
* INV-ABC-1051 ($2,550): approved by the project manager, prepared and exported to the
  mock accounting provider.
* INV-PSF-0907 ($1,900): approved and prepared; left ready for export for the demo.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import OrgContext
from app.modules.accounting import service as accounting
from app.modules.accounting.providers import MockAccountingProvider
from app.modules.approvals import service as approvals
from app.modules.approvals.models import ApprovalEntity
from app.modules.cost_codes.models import CostCode
from app.modules.invoices.models import Invoice, InvoiceStatus
from app.modules.organizations.models import Organization
from app.modules.vendors.models import Vendor
from app.seed.purchasing import _ctx
from app.workers import queue
from app.workers.models import Job

AP = "alex.ap@abc-construction.example"
PM = "morgan.pm@abc-construction.example"

VENDOR_REFS = {
    "V-ABCSTL": "MOCK-V-1001",
    "V-METRO": "MOCK-V-1002",
    "V-BLDPRO": "MOCK-V-1003",
    "V-NSTAR": "MOCK-V-1004",
    "V-CWPLB": "MOCK-V-1005",
    "V-PRAIRIE": "MOCK-V-1006",
    "V-LAKESHR": "MOCK-V-1007",
    "V-GRANITE": "MOCK-V-1008",
    "V-SUMMIT": "MOCK-V-1009",
    "V-OLDTOWN": "MOCK-V-1010",
}
GL_ACCOUNTS = {
    "01-500": "5010",
    "03-300": "5030",
    "05-120": "5050",
    "06-100": "5060",
    "07-500": "5070",
    "09-200": "5090",
    "22-000": "5220",
    "23-000": "5230",
    "26-000": "5260",
    # "31-000" intentionally unmapped
}
EXPORT_NOW = "INV-ABC-1051"
LEAVE_READY = "INV-PSF-0907"


def seed_accounting(db: Session, abc: Organization) -> int:
    changed = 0
    for v in db.scalars(select(Vendor).where(Vendor.organization_id == abc.id)):
        ref = VENDOR_REFS.get(v.vendor_code)
        if ref and not v.external_accounting_id:
            v.external_accounting_id = ref
            changed += 1
    for c in db.scalars(select(CostCode).where(CostCode.organization_id == abc.id)):
        account = GL_ACCOUNTS.get(c.code)
        if account and accounting.gl_account(c) is None:
            c.external_mapping_json = {
                **(c.external_mapping_json or {}),
                accounting.GL_KEY: account,
            }
            changed += 1
    accounting.connection(db, abc.id)
    db.flush()

    for number in (EXPORT_NOW, LEAVE_READY):
        inv = db.scalars(
            select(Invoice).where(
                Invoice.organization_id == abc.id, Invoice.invoice_number == number
            )
        ).one_or_none()
        if inv is None:
            continue
        if inv.status is InvoiceStatus.PENDING_APPROVAL:
            request = approvals.active_request(db, abc.id, ApprovalEntity.INVOICE, inv.id)
            if request is not None:
                approvals.decide(
                    db, _ctx(db, abc, PM), request, "approve", "Matches PO and receipt"
                )
                db.flush()
                changed += 1
        ap = _ctx(db, abc, AP)
        if inv.status is InvoiceStatus.APPROVED and accounting.build_preview(db, inv).ok:
            accounting.prepare(db, ap, inv, inv.version)
            db.flush()
            changed += 1
        if number == EXPORT_NOW and inv.status is InvoiceStatus.READY_FOR_EXPORT:
            _export_via_mock(db, ap, inv)
            changed += 1
    return changed


def _export_via_mock(db: Session, ctx: OrgContext, inv: Invoice) -> None:
    """Same path the worker takes, run inline against the mock provider."""
    event = accounting.request_export(db, ctx, inv)
    db.flush()

    @contextmanager
    def scope() -> Iterator[Session]:
        yield db

    accounting.run_export(scope, inv.organization_id, event.id, MockAccountingProvider(scope))
    job = db.scalars(
        select(Job).where(
            Job.organization_id == inv.organization_id,
            Job.job_type == accounting.EXPORT_JOB,
            Job.idempotency_key == f"{event.id}:{event.job_round}",
        )
    ).one_or_none()
    if job is not None:
        queue.mark_succeeded(job)
