"""Project, assignment and budget use cases."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.money import quantize_amount
from app.core.tenancy import OrgContext, TenantRepository
from app.modules.audit.service import record_audit
from app.modules.cost_codes.models import CostCode
from app.modules.organizations.models import MembershipStatus, Organization, OrganizationMembership
from app.modules.projects.access import ensure_project_access
from app.modules.projects.models import Project, ProjectAssignment, ProjectBudget
from app.modules.users.models import User, UserStatus


class BusinessRuleError(AppError):
    status_code = 422
    code = "business_rule_violation"


class ProjectRepository(TenantRepository[Project]):
    model = Project
    entity_label = "Project"

    def get_accessible(self, project_id: uuid.UUID, *, for_update: bool = False) -> Project:
        project = self.get(project_id, for_update=for_update)
        ensure_project_access(self.ctx, project.id)
        return project


def ensure_active_member(db: Session, ctx: OrgContext, user_id: uuid.UUID) -> User:
    """The user must be an active member of the caller's organization."""
    user = db.scalars(
        select(User)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .where(
            User.id == user_id,
            User.status == UserStatus.ACTIVE,
            OrganizationMembership.organization_id == ctx.organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
        )
    ).one_or_none()
    if user is None:
        raise NotFoundError("User not found in this organization")
    return user


# --- Assignments -----------------------------------------------------------------------------


def assign_user(db: Session, ctx: OrgContext, project: Project, user_id: uuid.UUID) -> None:
    ensure_active_member(db, ctx, user_id)
    exists = db.scalar(
        select(ProjectAssignment.id).where(
            ProjectAssignment.project_id == project.id, ProjectAssignment.user_id == user_id
        )
    )
    if exists:
        raise ConflictError("User is already assigned to this project")
    db.add(
        ProjectAssignment(
            organization_id=ctx.organization_id,
            project_id=project.id,
            user_id=user_id,
            created_by_user_id=ctx.user_id,
        )
    )
    record_audit(
        db,
        ctx=ctx,
        action="project.member_assigned",
        entity_type="project",
        entity_id=project.id,
        after={"user_id": user_id},
    )


def unassign_user(db: Session, ctx: OrgContext, project: Project, user_id: uuid.UUID) -> None:
    assignment = db.scalars(
        select(ProjectAssignment).where(
            ProjectAssignment.organization_id == ctx.organization_id,
            ProjectAssignment.project_id == project.id,
            ProjectAssignment.user_id == user_id,
        )
    ).one_or_none()
    if assignment is None:
        raise NotFoundError("Assignment not found")
    db.delete(assignment)
    record_audit(
        db,
        ctx=ctx,
        action="project.member_unassigned",
        entity_type="project",
        entity_id=project.id,
        before={"user_id": user_id},
    )


# --- Budgets ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class BudgetLine:
    budget: ProjectBudget
    cost_code: CostCode


def today_for(db: Session, organization_id: uuid.UUID) -> date:
    """Today's date in the organization's timezone."""
    org = db.get_one(Organization, organization_id)
    return datetime.now(ZoneInfo(org.timezone or "UTC")).date()


def effective_budgets(
    db: Session, organization_id: uuid.UUID, project_ids: Iterable[uuid.UUID], as_of: date
) -> dict[tuple[uuid.UUID, uuid.UUID], ProjectBudget]:
    """The budget in force on ``as_of`` per (project, cost code) (PROC-06).

    The revision with the latest ``effective_date`` on or before ``as_of`` wins; revisions
    with the same date are ordered by version. Future-dated revisions are not yet in force;
    a back-dated revision does not override a later-dated one. History is never modified.
    """
    chosen: dict[tuple[uuid.UUID, uuid.UUID], ProjectBudget] = {}
    for b in db.scalars(
        select(ProjectBudget).where(
            ProjectBudget.organization_id == organization_id,
            ProjectBudget.project_id.in_(list(project_ids)),
            ProjectBudget.effective_date <= as_of,
        )
    ):
        key = (b.project_id, b.cost_code_id)
        cur = chosen.get(key)
        if cur is None or (b.effective_date, b.version) > (cur.effective_date, cur.version):
            chosen[key] = b
    return chosen


def current_budget(db: Session, ctx: OrgContext, project_id: uuid.UUID) -> list[BudgetLine]:
    """The budget in force today per cost code (see ``effective_budgets``)."""
    budgets = effective_budgets(
        db, ctx.organization_id, [project_id], today_for(db, ctx.organization_id)
    )
    codes = {
        c.id: c
        for c in db.scalars(
            select(CostCode).where(
                CostCode.organization_id == ctx.organization_id,
                CostCode.id.in_({cid for _, cid in budgets}),
            )
        )
    }
    lines = [BudgetLine(b, codes[cid]) for (_, cid), b in budgets.items()]
    return sorted(lines, key=lambda ln: ln.cost_code.code)


def budget_history(
    db: Session, ctx: OrgContext, project_id: uuid.UUID, cost_code_id: uuid.UUID | None
) -> list[BudgetLine]:
    stmt = (
        select(ProjectBudget, CostCode)
        .join(CostCode, CostCode.id == ProjectBudget.cost_code_id)
        .where(
            ProjectBudget.organization_id == ctx.organization_id,
            ProjectBudget.project_id == project_id,
        )
        .order_by(CostCode.code, ProjectBudget.version.desc())
    )
    if cost_code_id:
        stmt = stmt.where(ProjectBudget.cost_code_id == cost_code_id)
    return [BudgetLine(b, c) for b, c in db.execute(stmt).all()]


def revise_budget(
    db: Session,
    ctx: OrgContext,
    project: Project,
    *,
    cost_code_id: uuid.UUID,
    amount: Decimal,
    effective_date: date,
    reason: str | None,
) -> BudgetLine:
    """Append a new budget version. History rows are never modified."""
    cost_code = db.scalars(
        select(CostCode).where(
            CostCode.organization_id == ctx.organization_id, CostCode.id == cost_code_id
        )
    ).one_or_none()
    if cost_code is None:
        raise NotFoundError("Cost code not found")
    if not cost_code.active:
        raise BusinessRuleError("Cost code is inactive")
    if amount < 0:
        raise BusinessRuleError("Budget amount cannot be negative")

    # The project row lock (taken by the caller) serializes concurrent revisions;
    # the unique (project, cost_code, version) constraint is the backstop.
    previous = db.scalars(
        select(ProjectBudget)
        .where(
            ProjectBudget.organization_id == ctx.organization_id,
            ProjectBudget.project_id == project.id,
            ProjectBudget.cost_code_id == cost_code_id,
        )
        .order_by(ProjectBudget.version.desc())
        .limit(1)
    ).one_or_none()
    if previous is not None and not (reason and reason.strip()):
        raise BusinessRuleError("A reason is required when revising an existing budget")

    org = db.get_one(Organization, ctx.organization_id)
    budget = ProjectBudget(
        organization_id=ctx.organization_id,
        project_id=project.id,
        cost_code_id=cost_code_id,
        budget_amount=quantize_amount(amount),
        currency=org.default_currency,
        effective_date=effective_date,
        version=(previous.version + 1) if previous else 1,
        reason=reason,
        created_by_user_id=ctx.user_id,
    )
    db.add(budget)
    db.flush()
    record_audit(
        db,
        ctx=ctx,
        action="project.budget_revised",
        entity_type="project",
        entity_id=project.id,
        before=(
            {
                "cost_code": cost_code.code,
                "budget_amount": previous.budget_amount,
                "version": previous.version,
            }
            if previous
            else None
        ),
        after={
            "cost_code": cost_code.code,
            "budget_amount": budget.budget_amount,
            "version": budget.version,
            "effective_date": effective_date,
        },
        reason=reason,
    )
    return BudgetLine(budget, cost_code)
