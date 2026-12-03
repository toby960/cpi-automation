"""Project-level access for project-scoped roles (project manager, site supervisor).

A project-scoped user can access a project if they are assigned to it or are its
project manager. Inaccessible projects are reported as *not found*.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, union
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.core.tenancy import OrgContext
from app.modules.projects.models import Project, ProjectAssignment


def accessible_project_ids(
    db: Session, organization_id: uuid.UUID, user_id: uuid.UUID
) -> frozenset[uuid.UUID]:
    stmt = union(
        select(ProjectAssignment.project_id).where(
            ProjectAssignment.organization_id == organization_id,
            ProjectAssignment.user_id == user_id,
        ),
        select(Project.id).where(
            Project.organization_id == organization_id,
            Project.project_manager_user_id == user_id,
        ),
    )
    return frozenset(db.scalars(stmt))


def can_access_project(ctx: OrgContext, project_id: uuid.UUID) -> bool:
    return not ctx.is_project_scoped or project_id in ctx.project_ids


def ensure_project_access(ctx: OrgContext, project_id: uuid.UUID) -> None:
    if not can_access_project(ctx, project_id):
        raise NotFoundError("Project not found")
