"""Fictional master data for the demo organizations (Phase 2). Idempotent by natural keys.

The default (small) demo seeds only the subset the demo story and its two extra invoices
use (``DEMO_*`` below). The full set, with a second tenant, is for automated tests and the
browser-test database."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.audit.models import ActorType
from app.modules.audit.service import record_audit
from app.modules.cost_codes.models import CostCode
from app.modules.materials.models import Material
from app.modules.organizations.models import Organization
from app.modules.projects.models import Project, ProjectAssignment, ProjectBudget, ProjectStatus
from app.modules.users.models import User
from app.modules.vendors.models import Vendor, VendorStatus

COST_CODES = [
    ("01-500", "Temporary facilities & controls", "General requirements"),
    ("03-300", "Cast-in-place concrete", "Concrete"),
    ("05-120", "Structural steel framing", "Metals"),
    ("06-100", "Rough carpentry", "Wood"),
    ("07-500", "Membrane roofing", "Thermal & moisture"),
    ("09-200", "Plaster & gypsum board", "Finishes"),
    ("22-000", "Plumbing", "MEP"),
    ("23-000", "HVAC", "MEP"),
    ("26-000", "Electrical", "MEP"),
    ("31-000", "Earthwork", "Sitework"),
]

PROJECTS = [
    # code, name, city, status, pm email, budgets {cost code: amount}
    (
        "DOB-2026",
        "Downtown Office Building",
        "Chicago",
        ProjectStatus.ACTIVE,
        "morgan.pm@abc-construction.example",
        {"03-300": "420000.00", "05-120": "610000.00", "26-000": "285000.00", "01-500": "45000.00"},
    ),
    (
        "WMC-2026",
        "Westside Medical Center",
        "Oak Park",
        ProjectStatus.ACTIVE,
        "morgan.pm@abc-construction.example",
        {"03-300": "380000.00", "22-000": "240000.00", "23-000": "310000.00"},
    ),
    (
        "RRD-2026",
        "Riverside Retail Development",
        "Naperville",
        ProjectStatus.ACTIVE,
        None,
        {"06-100": "150000.00", "07-500": "95000.00", "09-200": "120000.00"},
    ),
    (
        "NWE-2027",
        "North Warehouse Expansion",
        "Elgin",
        ProjectStatus.DRAFT,
        None,
        {"31-000": "210000.00", "03-300": "260000.00"},
    ),
]

VENDORS = [
    # code, display name, terms, status, approved
    ("V-ABCSTL", "ABC Steel Supply", "Net 30", VendorStatus.ACTIVE, True),
    ("V-METRO", "Metro Concrete & Materials", "Net 30", VendorStatus.ACTIVE, True),
    ("V-BLDPRO", "BuildPro Electrical", "Net 45", VendorStatus.ACTIVE, True),
    ("V-NSTAR", "Northstar Lumber", "2% 10, Net 30", VendorStatus.ACTIVE, True),
    ("V-CWPLB", "Citywide Plumbing Supply", "Net 30", VendorStatus.ACTIVE, True),
    ("V-PRAIRIE", "Prairie Steel Fabricators", "Net 30", VendorStatus.ACTIVE, True),
    ("V-LAKESHR", "Lakeshore Structural Metals", "Net 60", VendorStatus.ACTIVE, True),
    ("V-SUMMIT", "Summit HVAC Distributors", "Net 30", VendorStatus.ACTIVE, False),
    ("V-GRANITE", "Granite Earthworks Rental", "Due on receipt", VendorStatus.PENDING, False),
    ("V-OLDTOWN", "Old Town Roofing Supply", "Net 30", VendorStatus.SUSPENDED, False),
]

MATERIALS = [
    ("STL-W12X26", "W12x26 steel beam, 20 ft", "Steel", "ea"),
    ("STL-W14X30", "W14x30 steel beam, 30 ft", "Steel", "ea"),
    ("STL-HSS4X4", "HSS 4x4x1/4 steel tube, 20 ft", "Steel", "ea"),
    ("STL-REBAR4", "#4 rebar, grade 60, 20 ft", "Steel", "ea"),
    ("CON-4000", "Ready-mix concrete, 4000 psi", "Concrete", "cy"),
    ("CON-5000", "Ready-mix concrete, 5000 psi", "Concrete", "cy"),
    ("CON-BLOCK8", "CMU block 8 in", "Concrete", "ea"),
    ("LUM-2X4-8", "2x4 SPF stud, 8 ft", "Lumber", "ea"),
    ("LUM-2X10-12", "2x10 SYP joist, 12 ft", "Lumber", "ea"),
    ("LUM-PLY34", "3/4 in plywood sheathing, 4x8", "Lumber", "sht"),
    ("ELC-THHN12", "THHN 12 AWG copper wire, 500 ft", "Electrical", "roll"),
    ("ELC-EMT34", "3/4 in EMT conduit, 10 ft", "Electrical", "ea"),
    ("ELC-PNL200", "200A load center panel", "Electrical", "ea"),
    ("PLB-PEX34", "3/4 in PEX tubing, 100 ft", "Plumbing", "roll"),
    ("PLB-PVC4", "4 in PVC DWV pipe, 10 ft", "Plumbing", "ea"),
    ("PLB-WH50", "50 gal water heater", "Plumbing", "ea"),
    ("HVC-DUCT12", "12 in round galvanized duct, 5 ft", "HVAC", "ea"),
    ("DRY-58X12", "5/8 in Type X gypsum board, 4x12", "Finishes", "sht"),
    ("ROF-TPO60", "60 mil TPO membrane roll", "Roofing", "roll"),
    ("GEN-FENCE", "Temporary site fencing panel", "General", "ea"),
]

# The small demo seed: just what the steel-beam story and the concrete invoices need.
DEMO_COST_CODES = {"01-500", "03-300", "05-120", "06-100", "26-000"}
DEMO_PROJECTS = {"DOB-2026", "WMC-2026"}
DEMO_VENDORS = {"V-ABCSTL", "V-PRAIRIE", "V-LAKESHR", "V-METRO", "V-NSTAR"}
DEMO_MATERIALS = {
    "STL-W14X30",
    "STL-W12X26",
    "STL-REBAR4",
    "CON-4000",
    "LUM-2X4-8",
    "LUM-PLY34",
    "ELC-THHN12",
    "GEN-FENCE",
}


def _get_or_create(
    db: Session,
    model: type[Any],
    lookup: dict[str, Any],
    values: dict[str, Any],
    org: Organization,
    entity_type: str,
) -> tuple[Any, bool]:
    obj = db.scalars(select(model).filter_by(organization_id=org.id, **lookup)).one_or_none()
    if obj is not None:
        return obj, False
    obj = model(organization_id=org.id, **lookup, **values)
    db.add(obj)
    db.flush()
    record_audit(
        db,
        action=f"seed.{entity_type}_created",
        entity_type=entity_type,
        entity_id=obj.id,
        organization_id=org.id,
        actor_type=ActorType.SYSTEM,
        after=lookup,
    )
    return obj, True


def seed_master_data(
    db: Session, abc: Organization, other: Organization | None, *, full: bool = False
) -> int:
    created = 0

    codes: dict[str, CostCode] = {}
    for code, name, category in COST_CODES:
        if not full and code not in DEMO_COST_CODES:
            continue
        cc, new = _get_or_create(
            db, CostCode, {"code": code}, {"name": name, "category": category}, abc, "cost_code"
        )
        codes[code] = cc
        created += new

    for code, name, terms, status, approved in VENDORS:
        if not full and code not in DEMO_VENDORS:
            continue
        _, new = _get_or_create(
            db,
            Vendor,
            {"vendor_code": code},
            {
                "legal_name": f"{name} LLC (fictional)",
                "display_name": name,
                "status": status,
                "approved_vendor": approved,
                "payment_terms": terms,
                "contact_email": f"orders@{code[2:].lower()}.example",
            },
            abc,
            "vendor",
        )
        created += new

    for sku, name, category, unit in MATERIALS:
        if not full and sku not in DEMO_MATERIALS:
            continue
        _, new = _get_or_create(
            db,
            Material,
            {"sku_or_code": sku},
            {"name": name, "category": category, "default_unit": unit},
            abc,
            "material",
        )
        created += new

    users = {u.email: u for u in db.scalars(select(User))}
    for code, name, city, project_status, pm_email, budgets in PROJECTS:
        if not full and code not in DEMO_PROJECTS:
            continue
        pm = users.get(pm_email) if pm_email else None
        project, new = _get_or_create(
            db,
            Project,
            {"project_code": code},
            {
                "name": name,
                "site_city": city,
                "site_state": "IL",
                "status": project_status,
                "customer_name": f"{name} Owner LLC (fictional)",
                "project_manager_user_id": pm.id if pm else None,
                "start_date": date(2026, 3, 1),
            },
            abc,
            "project",
        )
        created += new
        for cc_code, amount in budgets.items():
            if cc_code not in codes:
                continue
            exists = db.scalar(
                select(ProjectBudget.id).where(
                    ProjectBudget.project_id == project.id,
                    ProjectBudget.cost_code_id == codes[cc_code].id,
                )
            )
            if not exists:
                db.add(
                    ProjectBudget(
                        organization_id=abc.id,
                        project_id=project.id,
                        cost_code_id=codes[cc_code].id,
                        budget_amount=Decimal(amount),
                        currency="USD",
                        effective_date=date(2026, 3, 1),
                        version=1,
                        reason="Initial budget (demo seed)",
                    )
                )
                created += 1

    # Site supervisor works on the Downtown Office Building only.
    site = users.get("sam.site@abc-construction.example")
    downtown = db.scalars(
        select(Project).where(Project.organization_id == abc.id, Project.project_code == "DOB-2026")
    ).one()
    if site and not db.scalar(
        select(ProjectAssignment.id).where(
            ProjectAssignment.project_id == downtown.id, ProjectAssignment.user_id == site.id
        )
    ):
        db.add(ProjectAssignment(organization_id=abc.id, project_id=downtown.id, user_id=site.id))
        created += 1

    if other is None:
        db.flush()
        return created

    # The second tenant gets its own records so isolation can be demonstrated.
    _, new = _get_or_create(
        db,
        Project,
        {"project_code": "SB-HQ"},
        {"name": "Summit Builders HQ Renovation", "status": ProjectStatus.ACTIVE},
        other,
        "project",
    )
    created += new
    _, new = _get_or_create(
        db,
        Vendor,
        {"vendor_code": "V-ROCKY"},
        {
            "legal_name": "Rocky Ridge Aggregates LLC (fictional)",
            "display_name": "Rocky Ridge Aggregates",
            "status": VendorStatus.ACTIVE,
        },
        other,
        "vendor",
    )
    created += new
    db.flush()
    return created
