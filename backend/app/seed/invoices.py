"""Demo invoices (Phase 5) covering every matching scenario. Created through the
real invoice service so matching, exceptions and audit history are genuine.
Idempotent by invoice number. All data is fictional."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.invoices import service
from app.modules.invoices.models import EDITABLE_STATUSES, Invoice
from app.modules.organizations.models import Organization
from app.modules.purchase_orders.models import PurchaseOrder
from app.modules.vendors.models import Vendor
from app.seed.purchasing import _ctx

AP = "alex.ap@abc-construction.example"

# number, vendor code (None = unknown vendor), vendor name as printed, PO marker,
# description, qty, unit price, expected outcome (documentation only)
INVOICES = [
    (
        "INV-ABC-1048",
        "V-ABCSTL",
        "ABC Steel Supply",
        "seed:demo-po-steel-beams",
        "W12x26 steel beam, 20 ft",
        "100",
        "120.00",
        "quantity variance: 75 accepted",
    ),
    (
        "INV-MCM-2201",
        "V-METRO",
        "Metro Concrete & Materials",
        "seed:demo-po-concrete",
        "Ready-mix concrete, 4000 psi",
        "60",
        "165.00",
        "clean",
    ),
    (
        "INV MCM 2201",
        "V-METRO",
        "Metro Concrete & Materials",
        "seed:demo-po-concrete",
        "Ready-mix concrete, 4000 psi",
        "60",
        "165.00",
        "duplicate of INV-MCM-2201",
    ),
    (
        "INV-BPE-3310",
        "V-BLDPRO",
        "BuildPro Electrical",
        "seed:demo-po-wire",
        "THHN 12 AWG copper wire, 500 ft",
        "20",
        "220.00",
        "price variance +4.76%",
    ),
    (
        "INV-ABC-1051",
        "V-ABCSTL",
        "ABC Steel Supply",
        "seed:demo-po-fencing",
        "Temporary site fencing panel",
        "30",
        "85.00",
        "clean",
    ),
    (
        "INV-PSF-0907",
        "V-PRAIRIE",
        "Prairie Steel Fabricators",
        "seed:demo-po-hss",
        "HSS 4x4x1/4 steel tube, 20 ft",
        "20",
        "95.00",
        "clean partial (20 of 40)",
    ),
    (
        "INV-CPS-5520",
        "V-CWPLB",
        "Citywide Plumbing Supply",
        None,
        "50 gal water heater",
        "4",
        "640.00",
        "missing PO",
    ),
    (
        "INV-LR-118",
        None,
        "Lakeview Equipment Rentals",
        None,
        "Scissor lift rental, 1 week",
        "1",
        "1450.00",
        "unknown vendor, no PO",
    ),
]


# The small demo: a clean invoice awaiting approval, and a duplicate of it.
DEMO_INVOICES = {"INV-MCM-2201", "INV MCM 2201"}


def seed_invoices(db: Session, abc: Organization, *, full: bool = False) -> int:
    ctx = _ctx(db, abc, AP)
    created = 0
    for number, vendor_code, printed_name, po_marker, desc, qty, price, _outcome in INVOICES:
        if not full and number not in DEMO_INVOICES:
            continue
        vendor = (
            db.scalars(
                select(Vendor).where(
                    Vendor.organization_id == abc.id, Vendor.vendor_code == vendor_code
                )
            ).one_or_none()
            if vendor_code
            else None
        )
        po = (
            db.scalars(
                select(PurchaseOrder).where(
                    PurchaseOrder.organization_id == abc.id, PurchaseOrder.notes == po_marker
                )
            ).one_or_none()
            if po_marker
            else None
        )
        existing = db.scalars(
            select(Invoice).where(
                Invoice.organization_id == abc.id, Invoice.invoice_number == number
            )
        ).one_or_none()
        if existing is not None:
            # Self-repair: link the intended PO through the normal, audited correction
            # path (which re-runs matching). Nothing is deleted or rewritten.
            if po and existing.purchase_order_id is None and existing.status in EDITABLE_STATUSES:
                service.update(
                    db,
                    ctx,
                    existing,
                    existing.version,
                    {"purchase_order_id": po.id, "purchase_order_number_extracted": po.po_number},
                    None,
                )
                db.flush()
                created += 1
            continue
        total = (D(qty) * D(price)).quantize(D("0.01"))
        header = service.HeaderIn(
            invoice_number=number,
            vendor_id=vendor.id if vendor else None,
            vendor_name_extracted=printed_name,
            purchase_order_id=po.id if po else None,
            purchase_order_number_extracted=po.po_number if po else None,
            invoice_date=date(2026, 11, 28),
            due_date=date(2026, 12, 28),
            currency="USD",
            subtotal=None,
            tax_amount=D("0"),
            shipping_amount=D("0"),
            discount_amount=D("0"),
            total_amount=total,
        )
        service.create_manual(
            db,
            ctx,
            header,
            [
                service.LineIn(
                    description=desc,
                    quantity=D(qty),
                    unit_price=D(price),
                    unit_of_measure=None,
                    line_total=total,
                )
            ],
        )
        db.flush()
        created += 1
    return created
