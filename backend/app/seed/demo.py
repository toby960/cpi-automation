"""Idempotent demo seed: ``python -m app.seed.demo`` (or ``make seed``).

The default is a small demo: one fictional organization (ABC Construction Group), its seven
role users, a little master data, the complete steel-beam story (CLAUDE.md §12.1) and a
clean invoice with a duplicate of it. ``--full`` adds every test scenario and a second
tenant; automated tests and the browser-test database use that, and it is refused outside
development/test.

All organizations, people and emails are fictional (``.example`` is a reserved domain).
Rerunning never duplicates records: everything is looked up by a natural key first.
In staging/production it runs only with ``ALLOW_DEMO_SEED=true`` and a
``SEED_DEMO_PASSWORD`` of at least the normal minimum length (a hosted demo).
"""

from __future__ import annotations

import argparse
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
from app.modules.auth.security import MIN_PASSWORD_LENGTH, hash_demo_password, verify_password
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.users.models import User
from app.seed.accounting import seed_accounting
from app.seed.invoices import seed_invoices
from app.seed.master_data import seed_master_data
from app.seed.purchasing import seed_purchasing
from app.seed.requisitions import seed_requisitions
from app.seed.story import seed_story

# Fictional demo accounts only; development/test default. A hosted demo must set its own.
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

# A second tenant (full seed only), used to test that organizations cannot see each other.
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


def seed(db: Session, password: str = DEFAULT_DEMO_PASSWORD, *, full: bool = False) -> SeedReport:
    report = SeedReport()
    abc = _org(db, ABC_ORG, report)
    for spec in ABC_USERS:
        _user(db, abc, spec, password, report)
    other = None
    if full:
        other = _org(db, OTHER_ORG, report)
        for spec in OTHER_USERS:
            _user(db, other, spec, password, report)
    db.flush()
    report.created += seed_master_data(db, abc, other, full=full)
    report.created += seed_purchasing(db, abc, full=full)
    report.created += seed_invoices(db, abc, full=full)
    if full:
        report.created += seed_requisitions(db, abc)
    approvals_backfill.run(db)  # carry legacy approvals; open requests where missing
    report.created += seed_accounting(db, abc)
    report.created += seed_story(db, abc)  # the complete §12.1 narrative, end to end
    report.created += _enable_ai_assist(db, abc)
    return report


def _enable_ai_assist(db: Session, org: Organization) -> int:
    """Demo organization only: AI assistance on, with whatever provider is configured
    (mock by default). New organizations keep every feature off. An administrator's own
    choice is never overwritten on a rerun."""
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the fictional demo data.")
    parser.add_argument(
        "--full",
        action="store_true",
        help="every test scenario and a second tenant (development/test only)",
    )
    args = parser.parse_args(argv)
    settings = get_settings()
    dev = settings.app_env in (AppEnv.DEVELOPMENT, AppEnv.TEST)
    if args.full and not dev:
        print("--full is for development/test only.", file=sys.stderr)
        return 1
    if not dev and not settings.allow_demo_seed:
        print(
            "Refusing to seed demo data in staging/production. A hosted demo must set "
            "ALLOW_DEMO_SEED=true. Never do that where real customer data lives.",
            file=sys.stderr,
        )
        return 1
    password = os.environ.get("SEED_DEMO_PASSWORD", "")
    if not dev and (len(password) < MIN_PASSWORD_LENGTH or password == DEFAULT_DEMO_PASSWORD):
        print(
            f"Set SEED_DEMO_PASSWORD to a new value of at least {MIN_PASSWORD_LENGTH} "
            "characters for a hosted demo.",
            file=sys.stderr,
        )
        return 1
    password = password or DEFAULT_DEMO_PASSWORD
    with get_session_factory()() as db:
        report = seed(db, password, full=args.full)
        db.commit()
    print(f"Demo seed complete: {report.created} created, {report.existing} already present.")
    print("Demo accounts (fictional):")
    for spec in ABC_USERS + (OTHER_USERS if args.full else []):
        print(f"  {spec.role.value:<20} {spec.email}")
    if dev:
        print("Password:", password)
    else:
        print("Password: the SEED_DEMO_PASSWORD you set (not printed).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
