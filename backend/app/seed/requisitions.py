"""Demo requisitions and sourcing (Phase 7), through the real services. Idempotent via a
marker in the requisition notes. All fictional."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.approvals import service as approvals
from app.modules.approvals.models import ApprovalEntity
from app.modules.cost_codes.models import CostCode
from app.modules.materials.models import Material
from app.modules.organizations.models import Organization
from app.modules.projects.models import Project
from app.modules.requisitions import service as reqs
from app.modules.requisitions.models import Requisition
from app.modules.sourcing import service as sourcing
from app.modules.vendors.models import Vendor
from app.seed.purchasing import _ctx

SITE = "sam.site@abc-construction.example"
PM = "morgan.pm@abc-construction.example"
BUYER = "priya.procurement@abc-construction.example"
OWNER = "olivia.owner@abc-construction.example"


def seed_requisitions(db: Session, abc: Organization) -> int:
    today = datetime.now(UTC).date()

    def project(code: str) -> Project:
        return db.scalars(
            select(Project).where(Project.organization_id == abc.id, Project.project_code == code)
        ).one()

    def line(sku: str, cc: str, qty: str, price: str | None = None) -> reqs.LineIn:
        m = db.scalars(
            select(Material).where(Material.organization_id == abc.id, Material.sku_or_code == sku)
        ).one()
        code = db.scalars(
            select(CostCode).where(CostCode.organization_id == abc.id, CostCode.code == cc)
        ).one()
        return reqs.LineIn(
            description=m.name,
            quantity=D(qty),
            unit_of_measure=m.default_unit,
            material_id=m.id,
            cost_code_id=code.id,
            estimated_unit_price=D(price) if price else None,
        )

    def vendor(code: str) -> Vendor:
        return db.scalars(
            select(Vendor).where(Vendor.organization_id == abc.id, Vendor.vendor_code == code)
        ).one()

    created = 0

    def make(
        marker: str,
        who: str,
        proj: str,
        lines: list[reqs.LineIn],
        days: int,
        location: str | None,
        then: Callable[[Requisition], None] | None = None,
    ) -> None:
        nonlocal created
        if db.scalar(
            select(Requisition.id).where(
                Requisition.organization_id == abc.id, Requisition.notes == marker
            )
        ):
            return
        req = reqs.create(
            db,
            _ctx(db, abc, who),
            project_id=project(proj).id,
            needed_by=today + timedelta(days=days),
            delivery_location=location,
            justification="Demo request (fictional)",
            notes=marker,
            lines=lines,
        )
        if then:
            then(req)
        db.flush()
        created += 1

    def submit(req: Requisition, who: str) -> None:
        reqs.submit(db, _ctx(db, abc, who), req, req.version)

    def decide(req: Requisition, who: str, decision: str, comment: str | None = None) -> None:
        request = approvals.active_request(db, abc.id, ApprovalEntity.REQUISITION, req.id)
        if request is None:
            raise RuntimeError(f"No pending approval for {req.requisition_number}")
        approvals.decide(db, _ctx(db, abc, who), request, decision, comment)

    # Demo story steps 1-5: 100 beams, three quotes ready to compare and select.
    if not db.scalar(
        select(Requisition.id).where(
            Requisition.organization_id == abc.id, Requisition.notes == "seed:req-story-beams"
        )
    ):
        seed_story_requisition(db, abc, "seed:req-story-beams", "Level 3 framing")
        created += 1
    make(
        "seed:req-pending",
        SITE,
        "DOB-2026",
        [line("ELC-THHN12", "26-000", "40", "205")],
        10,
        "Level 2 electrical room",
        lambda r: submit(r, SITE),
    )

    def needs_info(r: Requisition) -> None:
        submit(r, PM)
        reqs.request_information(
            db, _ctx(db, abc, BUYER), r, r.version, "Which pour date and slump? Pump truck needed?"
        )

    make(
        "seed:req-needs-info",
        PM,
        "WMC-2026",
        [line("CON-5000", "03-300", "40", "172")],
        9,
        "Foundation pour, east side",
        needs_info,
    )
    make("seed:req-draft", SITE, "DOB-2026", [line("LUM-PLY34", "06-100", "60")], 12, None)

    def rejected(r: Requisition) -> None:
        submit(r, PM)
        decide(r, OWNER, "reject", "Duplicate of the earlier concrete request")

    make(
        "seed:req-rejected",
        PM,
        "WMC-2026",
        [line("CON-4000", "03-300", "20", "165")],
        8,
        "Foundation pour, west side",
        rejected,
    )
    return created


def seed_story_requisition(
    db: Session, abc: Organization, marker: str, purpose: str
) -> Requisition:
    """Demo story steps 1-5: 100 W14x30 beams requested, approved, sent for quotes to three
    suppliers, and three quotes received (ABC on time, Prairie cheaper but late, Lakeshore
    fastest but dearest). Selection is left to a person (or to the full story seed)."""
    today = datetime.now(UTC).date()

    def one(model: Any, **where: Any) -> Any:
        stmt = select(model).where(model.organization_id == abc.id)
        for k, v in where.items():
            stmt = stmt.where(getattr(model, k) == v)
        return db.scalars(stmt).one()

    material = one(Material, sku_or_code="STL-W14X30")
    req = reqs.create(
        db,
        _ctx(db, abc, SITE),
        project_id=one(Project, project_code="DOB-2026").id,
        needed_by=today + timedelta(days=14),
        delivery_location="Gate 2 laydown yard",
        justification=f"{purpose} (fictional demo)",
        notes=marker,
        lines=[
            reqs.LineIn(
                description=material.name,
                quantity=D("100"),
                unit_of_measure=material.default_unit,
                material_id=material.id,
                cost_code_id=one(CostCode, code="05-120").id,
                estimated_unit_price=D("120"),
            )
        ],
    )
    db.flush()
    reqs.submit(db, _ctx(db, abc, SITE), req, req.version)
    request = approvals.active_request(db, abc.id, ApprovalEntity.REQUISITION, req.id)
    if request is None:
        raise RuntimeError(f"No pending approval for {req.requisition_number}")
    approvals.decide(db, _ctx(db, abc, PM), request, "approve", f"Needed for {purpose.lower()}")
    buyer = _ctx(db, abc, BUYER)
    vendors = {c: one(Vendor, vendor_code=c) for c in ("V-ABCSTL", "V-PRAIRIE", "V-LAKESHR")}
    rfq = sourcing.create_rfq(
        db,
        buyer,
        req,
        [v.id for v in vendors.values()],
        today + timedelta(days=3),
        "Mill certificates required.",
    )
    sourcing.send_rfq(db, buyer, rfq)
    suffix = req.requisition_number.rsplit("-", 1)[-1]
    for code, price, days, terms in (
        ("V-ABCSTL", "120.00", 7, "Net 30"),
        ("V-PRAIRIE", "114.00", 21, "Net 30"),
        ("V-LAKESHR", "126.00", 5, "Net 60"),
    ):
        sourcing.add_quotation(
            db,
            buyer,
            req,
            vendor_id=vendors[code].id,
            header={
                "quote_number": f"Q-{code[2:]}-{suffix}",
                "quote_date": today,
                "valid_until": today + timedelta(days=30),
                "delivery_days": days,
                "payment_terms": terms,
            },
            lines=[
                {
                    "description": "W14x30 steel beam, 30 ft",
                    "quantity": "100",
                    "unit_of_measure": "ea",
                    "unit_price": price,
                }
            ],
        )
    db.flush()
    return req
