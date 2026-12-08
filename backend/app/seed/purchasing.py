"""Demo purchase orders and deliveries (Phase 4), created through the real services
so approvals, numbering and the audit trail are genuine. Idempotent via a marker
stored in the PO notes. All data is fictional."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.core.tenancy import OrgContext
from app.modules.cost_codes.models import CostCode
from app.modules.materials.models import Material
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.projects.access import accessible_project_ids
from app.modules.projects.models import Project
from app.modules.purchase_orders import service as po
from app.modules.purchase_orders.models import PurchaseOrder
from app.modules.purchase_orders.schemas import POLineIn
from app.modules.receiving import service as receiving
from app.modules.users.models import User
from app.modules.vendors.models import Vendor


def _ctx(db: Session, org: Organization, email: str) -> OrgContext:
    user = db.scalars(select(User).where(User.email == email)).one()
    membership = db.scalars(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.user_id == user.id,
        )
    ).one()
    return OrgContext(
        org.id,
        user.id,
        Role(membership.role),
        membership.id,
        accessible_project_ids(db, org.id, user.id),
    )


def _line(
    db: Session, org: Organization, sku: str, cost_code: str, qty: str, price: str
) -> POLineIn:
    material = db.scalars(
        select(Material).where(Material.organization_id == org.id, Material.sku_or_code == sku)
    ).one()
    cc = db.scalars(
        select(CostCode).where(CostCode.organization_id == org.id, CostCode.code == cost_code)
    ).one()
    return POLineIn(
        material_id=material.id,
        description=material.name,
        quantity_ordered=D(qty),
        unit_of_measure=material.default_unit,
        unit_price=D(price),
        cost_code_id=cc.id,
    )


def seed_purchasing(db: Session, abc: Organization, *, full: bool = False) -> int:
    """The small demo gets only the concrete PO (for a clean invoice and its duplicate);
    the steel-beam story creates its own PO. ``full`` adds every scenario PO."""
    procurement = "priya.procurement@abc-construction.example"
    pm = "morgan.pm@abc-construction.example"
    controller = "frank.finance@abc-construction.example"
    site = "sam.site@abc-construction.example"

    def project(code: str) -> Project:
        return db.scalars(
            select(Project).where(Project.organization_id == abc.id, Project.project_code == code)
        ).one()

    def vendor(code: str) -> Vendor:
        return db.scalars(
            select(Vendor).where(Vendor.organization_id == abc.id, Vendor.vendor_code == code)
        ).one()

    created = 0
    received = datetime.now(UTC) - timedelta(days=6)

    def make(
        marker: str,
        project_code: str,
        vendor_code: str,
        lines: list[POLineIn],
        approvers: list[str],
        then: Callable[[PurchaseOrder], None] | None = None,
    ) -> None:
        nonlocal created
        if db.scalar(
            select(PurchaseOrder.id).where(
                PurchaseOrder.organization_id == abc.id, PurchaseOrder.notes == marker
            )
        ):
            return
        order = po.create(
            db,
            _ctx(db, abc, procurement),
            project_id=project(project_code).id,
            vendor_id=vendor(vendor_code).id,
            order_date=None,
            header={"notes": marker, "tax_amount": D("0"), "shipping_amount": D("0")},
            lines_in=lines,
        )
        po.submit(db, _ctx(db, abc, procurement), order, order.version)
        for email in approvers:
            po.approve(db, _ctx(db, abc, email), order, order.version, "Demo approval")
        if then:
            then(order)
        db.flush()
        created += 1

    def send_and_ack(order: PurchaseOrder) -> None:
        po.send(db, _ctx(db, abc, procurement), order, order.version)
        po.acknowledge(db, _ctx(db, abc, procurement), order, order.version, "SO-ABC-77812")

    def deliveries(email: str, *accepted: str) -> Callable[[PurchaseOrder], None]:
        def run(order: PurchaseOrder) -> None:
            send_and_ack(order)
            line = po.lines_of(db, order)[0]
            for i, qty in enumerate(accepted):
                receiving.record_delivery(
                    db,
                    _ctx(db, abc, email),
                    purchase_order_id=order.id,
                    received_at=received + timedelta(days=2 * i),
                    delivery_location="Gate 2, laydown yard",
                    carrier_reference=f"BOL-{4400 + i}",
                    source_document_id=None,
                    notes="Demo delivery (fictional)",
                    lines=[
                        receiving.LineInput(line.id, D(qty), D(qty), D("0"), D("0"), None, None)
                    ],
                    over_receipt_reason=None,
                )

        return run

    def concrete() -> None:
        make(
            "seed:demo-po-concrete",
            "WMC-2026",
            "V-METRO",
            [_line(db, abc, "CON-4000", "03-300", "60", "165.00")],
            [pm, controller],
            deliveries(pm, "60"),
        )

    if not full:
        concrete()
        return created

    # Live-demo starting point: 100 beams ordered, 40 + 35 received, 25 outstanding.
    make(
        "seed:demo-po-steel-beams",
        "DOB-2026",
        "V-ABCSTL",
        [_line(db, abc, "STL-W12X26", "05-120", "100", "120.00")],
        [pm, controller],
        deliveries(site, "40", "35"),
    )
    concrete()
    make(
        "seed:demo-po-lumber",
        "RRD-2026",
        "V-NSTAR",
        [
            _line(db, abc, "LUM-2X4-8", "06-100", "500", "4.25"),
            _line(db, abc, "LUM-PLY34", "06-100", "120", "38.50"),
        ],
        [],
    )  # $6,745: awaiting PM-or-owner + controller-or-owner approval
    # Supporting POs for the invoice-matching demo (Phase 5).
    make(
        "seed:demo-po-wire",
        "WMC-2026",
        "V-BLDPRO",
        [_line(db, abc, "ELC-THHN12", "26-000", "20", "210.00")],
        [pm],
        deliveries(pm, "20"),
    )
    make(
        "seed:demo-po-fencing",
        "DOB-2026",
        "V-ABCSTL",
        [_line(db, abc, "GEN-FENCE", "01-500", "30", "85.00")],
        [pm],
        deliveries(site, "30"),
    )
    make(
        "seed:demo-po-hss",
        "DOB-2026",
        "V-PRAIRIE",
        [_line(db, abc, "STL-HSS4X4", "05-120", "40", "95.00")],
        [pm],
        deliveries(site, "20"),
    )
    return created
