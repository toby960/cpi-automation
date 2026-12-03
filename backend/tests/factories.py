"""Small builders for test data. Everything is fictional."""

from __future__ import annotations

import itertools

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.modules.auth.dependencies import CSRF_HEADER
from app.modules.auth.security import hash_password
from app.modules.cost_codes.models import CostCode
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
)
from app.modules.projects.models import Project, ProjectStatus
from app.modules.users.models import User
from app.modules.vendors.models import Vendor, VendorStatus

PASSWORD = "correct-horse-battery"
_seq = itertools.count(1)


def make_org(db: Session, name: str | None = None, **kwargs: object) -> Organization:
    org = Organization(name=name or f"Test Org {next(_seq)}", **kwargs)
    db.add(org)
    db.flush()
    return org


def make_user(db: Session, email: str | None = None, **kwargs: object) -> User:
    kwargs.setdefault("password_hash", hash_password(PASSWORD))
    user = User(
        email=email or f"user{next(_seq)}@example.test",
        full_name=str(kwargs.pop("full_name", "Test User")),
        **kwargs,
    )
    db.add(user)
    db.flush()
    return user


def add_member(
    db: Session,
    org: Organization,
    user: User,
    role: Role,
    status: MembershipStatus = MembershipStatus.ACTIVE,
) -> OrganizationMembership:
    membership = OrganizationMembership(
        organization_id=org.id, user_id=user.id, role=role, status=status
    )
    db.add(membership)
    db.flush()
    return membership


def make_member(db: Session, org: Organization, role: Role, **kwargs: object) -> User:
    user = make_user(db, **kwargs)
    add_member(db, org, user, role)
    return user


def login(client: TestClient, user: User, password: str = PASSWORD) -> TestClient:
    """Sign in and configure the client to send the CSRF header on later requests."""
    response = client.post("/api/v1/auth/login", json={"email": user.email, "password": password})
    assert response.status_code == 200, response.text
    client.headers[CSRF_HEADER] = response.json()["csrf_token"]
    return client


def make_project(db: Session, org: Organization, code: str = "P-1", **kwargs: object) -> Project:
    project = Project(
        organization_id=org.id,
        project_code=code,
        name=f"Project {code}",
        status=ProjectStatus.ACTIVE,
        **kwargs,
    )
    db.add(project)
    db.flush()
    return project


def make_vendor(db: Session, org: Organization, code: str = "V-1", **kwargs: object) -> Vendor:
    kwargs.setdefault("status", VendorStatus.ACTIVE)
    kwargs.setdefault("approved_vendor", True)
    vendor = Vendor(
        organization_id=org.id,
        vendor_code=code,
        legal_name=f"{code} LLC",
        display_name=f"Vendor {code}",
        **kwargs,
    )
    db.add(vendor)
    db.flush()
    return vendor


def make_cost_code(db: Session, org: Organization, code: str = "05-120") -> CostCode:
    cc = CostCode(organization_id=org.id, code=code, name=f"Cost code {code}")
    db.add(cc)
    db.flush()
    return cc
