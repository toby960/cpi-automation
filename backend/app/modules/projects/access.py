"""Project-level access for project-scoped roles (project manager, site supervisor).

A project-scoped user can access a project if they are assigned to it or are its
project manager. Inaccessible projects are reported as *not found*.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, union
from sqlalchemy.orm import Session

from app.core.errors import AppError, NotFoundError
from app.core.tenancy import OrgContext
from app.modules.projects.models import Project, ProjectAssignment, ProjectStatus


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


# --- Project lifecycle rules (PROC-12) --------------------------------------------------------

PS = ProjectStatus

# New purchasing commitments (requisitions, purchase orders) need an active project.
# Existing POs on an on-hold/completed project can still be received, closed or cancelled.
PURCHASING_STATUSES = frozenset({PS.ACTIVE})
# Budgets can be planned before and during the project, not after it ends.
BUDGETING_STATUSES = frozenset({PS.DRAFT, PS.ACTIVE, PS.ON_HOLD})

PROJECT_TRANSITIONS: dict[ProjectStatus, frozenset[ProjectStatus]] = {
    PS.DRAFT: frozenset({PS.ACTIVE, PS.ARCHIVED}),
    PS.ACTIVE: frozenset({PS.ON_HOLD, PS.COMPLETED}),
    PS.ON_HOLD: frozenset({PS.ACTIVE, PS.COMPLETED, PS.ARCHIVED}),
    PS.COMPLETED: frozenset({PS.ACTIVE, PS.ARCHIVED}),  # reopen, or archive
    PS.ARCHIVED: frozenset(),
}


class ProjectStateError(AppError):
    status_code = 422
    code = "business_rule_violation"


class ProjectTransitionError(AppError):
    status_code = 409
    code = "invalid_state_transition"


def ensure_open_for_purchasing(project: Project) -> None:
    """One rule and one message for requisitions and purchase orders."""
    if project.status not in PURCHASING_STATUSES:
        raise ProjectStateError(
            f"Project {project.project_code} is {project.status.value.replace('_', ' ')}; "
            "new requisitions and purchase orders need an active project"
        )


def ensure_open_for_budgeting(project: Project) -> None:
    if project.status not in BUDGETING_STATUSES:
        raise ProjectStateError(
            f"Project {project.project_code} is {project.status.value}; "
            "its budget can no longer be revised"
        )


def ensure_project_transition(current: ProjectStatus, target: ProjectStatus) -> None:
    if current is not target and target not in PROJECT_TRANSITIONS[current]:
        raise ProjectTransitionError(
            f"A project cannot move from {current.value.replace('_', ' ')} to "
            f"{target.value.replace('_', ' ')}",
            details={"from": current.value, "to": target.value},
        )
