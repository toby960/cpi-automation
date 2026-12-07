"""Idempotent demo seed: ``python -m app.seed.demo`` (or ``make seed``).

All organizations, people and emails are fictional (``.example`` is a reserved
domain). Rerunning never duplicates records: everything is looked up by a
natural key first. Refuses to run outside development/test.

Later phases extend ``seed()`` with projects, vendors, POs, deliveries and invoices.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import AppEnv, get_settings
from app.core.database import get_session_factory
from app.core.permissions import Role
from app.modules.approvals import backfill as approvals_backfill
from app.modules.audit.models import ActorType
from app.modules.audit.service import record_audit
from app.modules.auth.security import hash_demo_password, verify_password
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.users.models import User
from app.seed.accounting import seed_accounting
from app.seed.invoices import seed_invoices
from app.seed.master_data import seed_master_data
from app.seed.purchasing import seed_purchasing
from app.seed.requisitions import seed_requisitions
from app.seed.story import seed_story

# Fictional demo accounts only; main() refuses to run outside development/test.
DEFAULT_DEMO_PASSWORD = "demo-password-2026"  # noqa: S105


@dataclass(frozen=True)
class DemoUser:
    email: str
    full_name: str
    role: Role


ABC_ORG = "ABC Construction Group"
ABC_USERS = [
    DemoUser("olivia.owner@abc-construction.example", "Olivia Owner", Role.OWNER),
    DemoUser("frank.finance@abc-construction.example", "Frank Finance", Role.FINANCE_CONTROLLER),
    DemoUser("alex.ap@abc-construction.example", "Alex AP", Role.AP_SPECIALIST),
    DemoUser(
        "priya.procurement@abc-construction.example", "Priya Procurement", Role.PROCUREMENT_MANAGER
    ),
    DemoUser("morgan.pm@abc-construction.example", "Morgan PM", Role.PROJECT_MANAGER),
    DemoUser("sam.site@abc-construction.example", "Sam Site", Role.SITE_SUPERVISOR),
    DemoUser("ari.auditor@abc-construction.example", "Ari Auditor", Role.AUDITOR),
]

# A second tenant, used to demonstrate that organizations cannot see each other's data.
OTHER_ORG = "Summit Builders"
OTHER_USERS = [DemoUser("casey.admin@summit-builders.example", "Casey Admin", Role.ADMIN)]


@dataclass
class SeedReport:
    created: int = 0
    existing: int = 0

    def note(self, created: bool) -> None:
        if created:
            self.created += 1
        else:
            self.existing += 1


def _org(db: Session, name: str, report: SeedReport) -> Organization:
    org = db.scalars(
        select(Organization).where(Organization.name == name, Organization.is_demo.is_(True))
    ).one_or_none()
    report.note(org is None)
    if org is None:
        org = Organization(
            name=name,
            legal_name=f"{name} LLC (fictional)",
            is_demo=True,
            default_currency="USD",
            timezone="America/Chicago",
        )
        db.add(org)
        db.flush()
        record_audit(
            db,
            action="seed.organization_created",
            entity_type="organization",
            entity_id=org.id,
            organization_id=org.id,
            actor_type=ActorType.SYSTEM,
            after={"name": name, "is_demo": True},
        )
    return org


def _user(
    db: Session, org: Organization, spec: DemoUser, password: str, report: SeedReport
) -> None:
    user = db.scalars(select(User).where(User.email == spec.email)).one_or_none()
    report.note(user is None)
    if user is None:
        user = User(
            email=spec.email, full_name=spec.full_name, password_hash=hash_demo_password(password)
        )
        db.add(user)
        db.flush()
    elif not verify_password(user.password_hash, password):
        user.password_hash = hash_demo_password(password)

    membership = db.scalars(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.user_id == user.id,
        )
    ).one_or_none()
    if membership is None:
        db.add(OrganizationMembership(organization_id=org.id, user_id=user.id, role=spec.role))
        record_audit(
            db,
            action="seed.membership_created",
            entity_type="user",
            entity_id=user.id,
            organization_id=org.id,
            actor_type=ActorType.SYSTEM,
            after={"role": spec.role},
        )
    elif membership.role != spec.role:
        membership.role = spec.role


def seed(db: Session, password: str = DEFAULT_DEMO_PASSWORD) -> SeedReport:
    report = SeedReport()
    abc = _org(db, ABC_ORG, report)
    for spec in ABC_USERS:
        _user(db, abc, spec, password, report)
    other = _org(db, OTHER_ORG, report)
    for spec in OTHER_USERS:
        _user(db, other, spec, password, report)
    db.flush()
    report.created += seed_master_data(db, abc, other)
    report.created += seed_purchasing(db, abc)
    report.created += seed_invoices(db, abc)
    report.created += seed_requisitions(db, abc)
    approvals_backfill.run(db)  # carry legacy approvals; open requests where missing
    report.created += seed_accounting(db, abc)
    report.created += seed_story(db, abc)  # the complete §12.1 narrative, end to end
    report.created += _enable_ai_assist(db, abc)
    return report


def _enable_ai_assist(db: Session, org: Organization) -> int:
    """Demo organization only: AI assistance on, with whatever provider is configured
    (mock by default). New organizations keep every feature off. An administrator's own
    choice is never overwritten on a rerun (AI_OPPORTUNITIES_PLAN.md §6)."""
    from app.modules.ai_assist.features import FEATURES

    settings = dict(org.settings_json or {})
    if "ai" in settings:
        return 0
    settings["ai"] = {"features": dict.fromkeys(FEATURES, True)}
    org.settings_json = settings
    record_audit(
        db,
        action="organization.ai_features_changed",
        entity_type="organization",
        entity_id=org.id,
        organization_id=org.id,
        actor_type=ActorType.SYSTEM,
        after=settings["ai"]["features"],
        reason="Demo seed: AI assistance enabled for the fictional demo organization",
    )
    db.flush()
    return 1


def main() -> int:
    settings = get_settings()
    if settings.app_env not in (AppEnv.DEVELOPMENT, AppEnv.TEST):
        print("Refusing to seed demo data outside development/test.", file=sys.stderr)
        return 1
    password = os.environ.get("SEED_DEMO_PASSWORD", DEFAULT_DEMO_PASSWORD)
    with get_session_factory()() as db:
        report = seed(db, password)
        db.commit()
    print(f"Demo seed complete: {report.created} created, {report.existing} already present.")
    print("Demo accounts (fictional) — password:", password)
    for spec in ABC_USERS + OTHER_USERS:
        print(f"  {spec.role.value:<20} {spec.email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
