"""The complete demo narrative of CLAUDE.md §12.1, recorded end to end through the real
services, so one chain of linked records (and its audit timeline) shows the whole lifecycle:

 1-5  Foreman requests 100 W14x30 beams; PM approves; RFQs to three suppliers; three quotes;
      the recommended (cheapest on-time) quote is selected by procurement.
 6-8  Converted to a PO; PM and controller approve; sent; supplier acknowledges.
 9    Site receives 40, then 35 beams.
10-13 Supplier invoices 100 beams (PDF -> mock AI extraction); matching finds only 75
      accepted: a 25-unit quantity exception blocks approval.
14-16 AP asks the supplier for clarification (mock e-mail); the supplier sends a corrected
      invoice for 75 beams; the original is rejected as superseded.
17-19 The corrected invoice matches, PM and controller approve, it is exported to the mock
      accounting system.

Every step is resumable: a rerun completes a partially seeded story and never duplicates.
In the full (test) seed, the live-demo starting points (INV-ABC-1048 ...) are separate
records, left untouched. All data is fictional; the extraction uses the mock provider.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.extraction import pipeline
from app.ai.providers.mock import MockLLMProvider
from app.core.tenancy import OrgContext
from app.modules.approvals import service as approvals
from app.modules.approvals.models import ApprovalEntity
from app.modules.documents import service as documents
from app.modules.documents.models import DocumentType
from app.modules.exceptions import service as exceptions
from app.modules.exceptions.models import OPEN_STATUSES
from app.modules.invoices import service as invoices
from app.modules.invoices.models import Invoice, InvoiceStatus
from app.modules.notifications.models import Communication
from app.modules.organizations.models import Organization
from app.modules.purchase_orders import service as po_service
from app.modules.purchase_orders.models import POStatus, PurchaseOrder
from app.modules.receiving import service as receiving
from app.modules.receiving.models import COUNTED_STATUSES, DeliveryRecord
from app.modules.requisitions.models import Requisition, RequisitionStatus
from app.modules.sourcing import service as sourcing
from app.seed import accounting as accounting_seed
from app.seed.documents import (
    ABC_CONSTRUCTION,
    InvoiceDocument,
    InvoiceLine,
    Party,
    build_invoice_pdf,
    supplier_profile,
)
from app.seed.purchasing import _ctx
from app.seed.requisitions import seed_story_requisition
from app.storage.provider import get_storage
from app.workers import queue
from app.workers.models import Job

MARKER = "seed:story-complete"
SITE = "sam.site@abc-construction.example"
PM = "morgan.pm@abc-construction.example"
BUYER = "priya.procurement@abc-construction.example"
AP = "alex.ap@abc-construction.example"
CONTROLLER = "frank.finance@abc-construction.example"
ORIGINAL = "INV-ABC-2050"
CORRECTED = "INV-ABC-2050-R"


def seed_story(db: Session, abc: Organization) -> int:
    steps = 0
    ctx = {
        k: _ctx(db, abc, v)
        for k, v in {
            "site": SITE,
            "pm": PM,
            "buyer": BUYER,
            "ap": AP,
            "controller": CONTROLLER,
        }.items()
    }

    # 1-5: requisition, approval, RFQs, three quotes (shared with the live-demo helper).
    req = db.scalars(
        select(Requisition).where(
            Requisition.organization_id == abc.id, Requisition.notes == MARKER
        )
    ).one_or_none()
    if req is None:
        req = seed_story_requisition(db, abc, MARKER, "Level 4 framing")
        steps += 1
    if req.selected_quotation_id is None and req.status in (
        RequisitionStatus.APPROVED,
        RequisitionStatus.SOURCING,
    ):
        recommended = sourcing.comparison(db, req).recommended_id
        if recommended is None:
            raise RuntimeError("Story quotes produced no eligible recommendation")
        sourcing.select_quotation(db, ctx["buyer"], req, recommended, None)
        db.flush()
        steps += 1

    # 6-8: PO, approvals, send, acknowledge.
    po = db.scalars(
        select(PurchaseOrder).where(
            PurchaseOrder.organization_id == abc.id, PurchaseOrder.requisition_id == req.id
        )
    ).one_or_none()
    if po is None:
        po = sourcing.convert_to_po(db, ctx["buyer"], req)
        db.flush()
        steps += 1
    if po.status is POStatus.DRAFT:
        po_service.submit(db, ctx["buyer"], po, po.version)
        db.flush()
    for who in ("pm", "controller"):
        request = approvals.active_request(db, abc.id, ApprovalEntity.PURCHASE_ORDER, po.id)
        if request is not None:
            approvals.decide(db, ctx[who], request, "approve", "Matches the selected quote")
            db.flush()
            steps += 1
    if po.status is POStatus.APPROVED:
        po_service.send(db, ctx["buyer"], po, po.version)
        db.flush()
    if po.status is POStatus.SENT:
        po_service.acknowledge(db, ctx["buyer"], po, po.version, "ACK-ABC-7781")
        db.flush()
        steps += 1

    # 9: two partial deliveries.
    received = (
        db.scalar(
            select(func.count(DeliveryRecord.id)).where(
                DeliveryRecord.organization_id == abc.id,
                DeliveryRecord.purchase_order_id == po.id,
                DeliveryRecord.status.in_(COUNTED_STATUSES),
            )
        )
        or 0
    )
    line = po_service.lines_of(db, po)[0]
    for i, qty in enumerate(("40", "35")):
        if received > i:
            continue
        receiving.record_delivery(
            db,
            ctx["site"],
            purchase_order_id=po.id,
            received_at=datetime.now(UTC) - timedelta(days=2 - i),
            delivery_location="Gate 2 laydown yard",
            carrier_reference=f"BOL-ABC-{4410 + i}",
            source_document_id=None,
            notes="Remaining 25 beams on the next truck" if i else None,
            lines=[
                receiving.LineInput(
                    purchase_order_line_id=line.id,
                    quantity_delivered=D(qty),
                    quantity_accepted=D(qty),
                    quantity_damaged=D("0"),
                    quantity_rejected=D("0"),
                    unit_of_measure=line.unit_of_measure,
                    condition_notes=None,
                )
            ],
            over_receipt_reason=None,
        )
        db.flush()
        steps += 1

    # 10-13: the supplier bills all 100 beams.
    original = _invoice(db, abc, ORIGINAL) or _invoice_from_pdf(db, ctx["ap"], po, ORIGINAL, "100")
    # 14: AP asks the supplier (mock e-mail; recorded, not delivered).
    if original.status is InvoiceStatus.EXCEPTION:
        for exc in exceptions.for_entity(db, abc.id, "invoice", original.id):
            contacted = db.scalar(
                select(Communication.id).where(Communication.related_entity_id == exc.id)
            )
            if (
                exc.exception_type == "quantity_variance"
                and exc.status in OPEN_STATUSES
                and not contacted
            ):
                draft = exceptions.supplier_draft(db, exc)
                exceptions.contact_supplier(
                    db,
                    ctx["ap"],
                    exc,
                    draft.recipient or "orders@abcstl.example",
                    draft.subject,
                    draft.body,
                )
                db.flush()
                steps += 1
        # 15-16: the supplier confirms the last 25 are still to come and re-invoices 75.
        invoices.reject(
            db,
            ctx["ap"],
            original,
            original.version,
            f"Superseded by corrected invoice {CORRECTED}: supplier confirmed 25 beams are "
            "still to be delivered",
        )
        db.flush()
        steps += 1

    # 16-17: the corrected invoice matches cleanly.
    corrected = _invoice(db, abc, CORRECTED) or _invoice_from_pdf(
        db, ctx["ap"], po, CORRECTED, "75"
    )
    # 18: PM and controller approve ($9,000 tier).
    for who in ("pm", "controller"):
        request = approvals.active_request(db, abc.id, ApprovalEntity.INVOICE, corrected.id)
        if request is not None:
            approvals.decide(db, ctx[who], request, "approve", "Matches PO and accepted deliveries")
            db.flush()
            steps += 1
    # 19: export to the mock accounting system.
    if corrected.status is InvoiceStatus.APPROVED:
        from app.modules.accounting import service as accounting

        accounting.prepare(db, ctx["ap"], corrected, corrected.version)
        db.flush()
    if corrected.status is InvoiceStatus.READY_FOR_EXPORT:
        accounting_seed._export_via_mock(db, ctx["ap"], corrected)
        db.flush()
        steps += 1
    return steps


def _invoice(db: Session, org: Organization, number: str) -> Invoice | None:
    return db.scalars(
        select(Invoice).where(Invoice.organization_id == org.id, Invoice.invoice_number == number)
    ).one_or_none()


def _invoice_from_pdf(
    db: Session, ap: OrgContext, po: PurchaseOrder, number: str, qty: str
) -> Invoice:
    """Upload a supplier PDF, run the (mock) extraction job inline, create the invoice."""
    line = po_service.lines_of(db, po)[0]
    today = datetime.now(UTC).date()
    corrected = number == CORRECTED
    notes = (
        [
            f"Corrected invoice: replaces {ORIGINAL}. Bills the {qty} beams accepted on "
            "BOL-ABC-4410 and BOL-ABC-4411; the remaining beams will be invoiced on delivery.",
            "Mill certificates enclosed.",
        ]
        if corrected
        else ["Mill certificates enclosed. Deliveries BOL-ABC-4410 and BOL-ABC-4411."]
    )
    pdf = build_invoice_pdf(
        InvoiceDocument(
            supplier=supplier_profile("ABC Steel Supply"),
            bill_to=ABC_CONSTRUCTION,
            ship_to=Party(
                "Downtown Office Building",
                ("Gate 2 laydown yard", "215 W Madison Street", "Chicago, IL 60606"),
            ),
            invoice_number=number,
            invoice_date=today,
            due_date=today + timedelta(days=30),
            po_number=po.po_number,
            lines=[
                InvoiceLine(
                    line.description,
                    D(qty),
                    line.unit_of_measure,
                    line.unit_price.quantize(D("0.01")),
                )
            ],
            payment_terms="Net 30",
            notes=notes,
        )
    )
    storage = get_storage()
    uploaded = documents.upload(
        db,
        ap,
        storage,
        data=pdf,
        filename=f"{number}.pdf",
        document_type=DocumentType.INVOICE,
        process=True,
    )
    db.flush()
    job = db.scalars(
        select(Job).where(
            Job.organization_id == ap.organization_id,
            Job.job_type == pipeline.JOB_TYPE,
            Job.payload_json["document_id"].astext == str(uploaded.document.id),
        )
    ).first()
    if job is not None and job.status.value == "queued":

        @contextmanager
        def scope() -> Iterator[Session]:
            yield db

        pipeline.run_extraction(job, scope, storage, MockLLMProvider())
        queue.mark_succeeded(job)
        db.flush()
    inv = invoices.create_from_document(db, ap, uploaded.document.id)
    db.flush()
    return inv
