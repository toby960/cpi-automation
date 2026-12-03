"""Fixtures shared by integration tests."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.modules.projects.models import ProjectAssignment
from tests.factories import (
    make_cost_code,
    make_member,
    make_org,
    make_project,
    make_vendor,
)
from tests.po_helpers import World


@pytest.fixture
def world(db: Session) -> World:
    org = make_org(db, "ABC (PO test)")
    pm = make_member(db, org, Role.PROJECT_MANAGER, full_name="Morgan PM")
    project = make_project(db, org, "DOB", project_manager_user_id=pm.id)
    site = make_member(db, org, Role.SITE_SUPERVISOR, full_name="Sam Site")
    db.add(ProjectAssignment(organization_id=org.id, project_id=project.id, user_id=site.id))
    db.flush()
    return World(
        procurement=make_member(db, org, Role.PROCUREMENT_MANAGER, full_name="Priya"),
        pm=pm,
        controller=make_member(db, org, Role.FINANCE_CONTROLLER, full_name="Frank"),
        owner=make_member(db, org, Role.OWNER, full_name="Olivia"),
        site=site,
        other_site=make_member(db, org, Role.SITE_SUPERVISOR, full_name="Unassigned Site"),
        project=project,
        vendor_id=str(make_vendor(db, org, "V-STEEL").id),
        cost_code_id=str(make_cost_code(db, org).id),
    )
