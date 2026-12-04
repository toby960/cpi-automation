from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import StringConstraints, model_validator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.crud import apply_changes, check_version, escape_like, flush_or_conflict
from app.core.database import get_db
from app.core.money import AmountField, quantize_amount
from app.core.pagination import Page, PageParams, apply_sort, page_params, paginate
from app.core.permissions import Permission
from app.core.schemas import (
    Code,
    LongText,
    Name,
    PatchModel,
    RequestModel,
    ResponseModel,
    ShortText,
    reject_nulls,
)
from app.core.tenancy import OrgContext
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import require
from app.modules.projects import service
from app.modules.projects.access import ensure_open_for_budgeting, ensure_project_transition
from app.modules.projects.models import Project, ProjectAssignment, ProjectStatus
from app.modules.projects.service import BusinessRuleError, ProjectRepository
from app.modules.users.models import User

router = APIRouter(prefix="/projects", tags=["projects"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.PROJECTS_READ))]
CanManage = Annotated[OrgContext, Depends(require(Permission.PROJECTS_MANAGE))]
CanReadBudget = Annotated[OrgContext, Depends(require(Permission.BUDGETS_READ))]
CanManageBudget = Annotated[OrgContext, Depends(require(Permission.BUDGETS_MANAGE))]

State = Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)]
Postal = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)]
Country = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{2}$")
]


class _ProjectFields(RequestModel):
    @model_validator(mode="after")
    def _dates_ordered(self) -> _ProjectFields:
        start, end = getattr(self, "start_date", None), getattr(self, "end_date", None)
        if start and end and end < start:
            raise ValueError("end_date must be on or after start_date")
        return self


class ProjectCreate(_ProjectFields):
    project_code: Code
    name: Name
    description: LongText | None = None
    customer_name: ShortText | None = None
    site_address_line1: ShortText | None = None
    site_address_line2: ShortText | None = None
    site_city: ShortText | None = None
    site_state: State | None = None
    site_postal_code: Postal | None = None
    site_country: Country = "US"
    project_manager_user_id: uuid.UUID | None = None
    status: ProjectStatus = ProjectStatus.DRAFT
    start_date: date | None = None
    end_date: date | None = None


class ProjectUpdate(PatchModel, _ProjectFields):
    project_code: Code | None = None
    name: Name | None = None
    description: LongText | None = None
    customer_name: ShortText | None = None
    site_address_line1: ShortText | None = None
    site_address_line2: ShortText | None = None
    site_city: ShortText | None = None
    site_state: State | None = None
    site_postal_code: Postal | None = None
    site_country: Country | None = None
    project_manager_user_id: uuid.UUID | None = None
    status: ProjectStatus | None = None
    start_date: date | None = None
    end_date: date | None = None


class UserRef(ResponseModel):
    id: uuid.UUID
    full_name: str


class ProjectOut(ResponseModel):
    id: uuid.UUID
    project_code: str
    name: str
    description: str | None
    customer_name: str | None
    site_address_line1: str | None
    site_address_line2: str | None
    site_city: str | None
    site_state: str | None
    site_postal_code: str | None
    site_country: str
    project_manager: UserRef | None
    status: ProjectStatus
    start_date: date | None
    end_date: date | None
    version: int
    created_at: datetime
    updated_at: datetime


class AssignmentCreate(RequestModel):
    user_id: uuid.UUID


class AssignmentOut(ResponseModel):
    user_id: uuid.UUID
    full_name: str
    email: str
    assigned_at: datetime


class BudgetRevisionCreate(RequestModel):
    cost_code_id: uuid.UUID
    budget_amount: AmountField
    effective_date: date
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class BudgetLineOut(ResponseModel):
    id: uuid.UUID
    cost_code_id: uuid.UUID
    cost_code: str
    cost_code_name: str
    budget_amount: AmountField
    currency: str
    effective_date: date
    version: int
    reason: str | None
    created_at: datetime


class BudgetOut(ResponseModel):
    project_id: uuid.UUID
    currency: str | None
    total_budget: AmountField
    lines: list[BudgetLineOut]


_AUDITED = (
    "project_code",
    "name",
    "description",
    "customer_name",
    "site_address_line1",
    "site_address_line2",
    "site_city",
    "site_state",
    "site_postal_code",
    "site_country",
    "project_manager_user_id",
    "status",
    "start_date",
    "end_date",
)


def _snapshot(p: Project) -> dict[str, Any]:
    return {f: getattr(p, f) for f in _AUDITED}


def _to_out(projects: list[Project], db: Session) -> list[ProjectOut]:
    pm_ids = {p.project_manager_user_id for p in projects if p.project_manager_user_id}
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(pm_ids)))} if pm_ids else {}
    out = []
    for p in projects:
        pm = users.get(p.project_manager_user_id) if p.project_manager_user_id else None
        data = {f: getattr(p, f) for f in ProjectOut.model_fields if f != "project_manager"}
        out.append(
            ProjectOut(
                **data, project_manager=UserRef(id=pm.id, full_name=pm.full_name) if pm else None
            )
        )
    return out


def _line_out(line: service.BudgetLine) -> BudgetLineOut:
    b = line.budget
    return BudgetLineOut(
        id=b.id,
        cost_code_id=b.cost_code_id,
        cost_code=line.cost_code.code,
        cost_code_name=line.cost_code.name,
        budget_amount=b.budget_amount,
        currency=b.currency,
        effective_date=b.effective_date,
        version=b.version,
        reason=b.reason,
        created_at=b.created_at,
    )


# --- Projects --------------------------------------------------------------------------------


@router.get("", response_model=Page[ProjectOut])
def list_projects(
    ctx: CanRead,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Query(max_length=100)] = None,
    project_status: Annotated[ProjectStatus | None, Query(alias="status")] = None,
) -> Page[ProjectOut]:
    stmt = ProjectRepository(db, ctx).scoped_select()
    if ctx.is_project_scoped:
        stmt = stmt.where(Project.id.in_(ctx.project_ids))
    if q:
        term = f"%{escape_like(q)}%"
        stmt = stmt.where(or_(Project.project_code.ilike(term), Project.name.ilike(term)))
    if project_status:
        stmt = stmt.where(Project.status == project_status)
    stmt = apply_sort(
        stmt,
        params.sort,
        {
            "project_code": Project.project_code,
            "name": Project.name,
            "status": Project.status,
            "start_date": Project.start_date,
        },
        [Project.project_code, Project.id],
    )
    items, total = paginate(db, stmt, params)
    return Page(items=_to_out(items, db), total=total, limit=params.limit, offset=params.offset)


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, ctx: CanManage, db: DbSession) -> ProjectOut:
    if body.project_manager_user_id:
        service.ensure_active_member(db, ctx, body.project_manager_user_id)
    project = ProjectRepository(db, ctx).add(Project(**body.model_dump()))
    flush_or_conflict(db, f"Project code '{body.project_code}' already exists")
    record_audit(
        db,
        ctx=ctx,
        action="project.created",
        entity_type="project",
        entity_id=project.id,
        after=_snapshot(project),
    )
    db.commit()
    return _to_out([project], db)[0]


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: uuid.UUID, ctx: CanRead, db: DbSession) -> ProjectOut:
    return _to_out([ProjectRepository(db, ctx).get_accessible(project_id)], db)[0]


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: uuid.UUID, body: ProjectUpdate, ctx: CanManage, db: DbSession
) -> ProjectOut:
    project = ProjectRepository(db, ctx).get_accessible(project_id, for_update=True)
    check_version(project.version, body.version)
    changes = body.changes()
    reject_nulls(changes, ["project_code", "name", "status", "site_country"])
    if changes.get("project_manager_user_id"):
        service.ensure_active_member(db, ctx, changes["project_manager_user_id"])
    if changes.get("status"):
        ensure_project_transition(project.status, changes["status"])
    start = changes.get("start_date", project.start_date)
    end = changes.get("end_date", project.end_date)
    if start and end and end < start:
        raise BusinessRuleError("end_date must be on or after start_date")
    before, after = apply_changes(project, changes)
    if after:
        flush_or_conflict(db, f"Project code '{project.project_code}' already exists")
        action = "project.status_changed" if "status" in after else "project.updated"
        record_audit(
            db,
            ctx=ctx,
            action=action,
            entity_type="project",
            entity_id=project.id,
            before=before,
            after=after,
        )
    db.commit()
    db.refresh(project)
    return _to_out([project], db)[0]


# --- Assignments -----------------------------------------------------------------------------


@router.get("/{project_id}/members", response_model=list[AssignmentOut])
def list_project_members(project_id: uuid.UUID, ctx: CanRead, db: DbSession) -> list[AssignmentOut]:
    project = ProjectRepository(db, ctx).get_accessible(project_id)
    rows = db.execute(
        select(ProjectAssignment, User)
        .join(User, User.id == ProjectAssignment.user_id)
        .where(
            ProjectAssignment.organization_id == ctx.organization_id,
            ProjectAssignment.project_id == project.id,
        )
        .order_by(User.full_name)
    ).all()
    return [
        AssignmentOut(user_id=u.id, full_name=u.full_name, email=u.email, assigned_at=a.created_at)
        for a, u in rows
    ]


@router.post(
    "/{project_id}/members", status_code=status.HTTP_201_CREATED, response_model=list[AssignmentOut]
)
def assign_project_member(
    project_id: uuid.UUID, body: AssignmentCreate, ctx: CanManage, db: DbSession
) -> list[AssignmentOut]:
    project = ProjectRepository(db, ctx).get_accessible(project_id, for_update=True)
    service.assign_user(db, ctx, project, body.user_id)
    db.commit()
    return list_project_members(project_id, ctx, db)


@router.delete("/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def unassign_project_member(
    project_id: uuid.UUID, user_id: uuid.UUID, ctx: CanManage, db: DbSession
) -> None:
    project = ProjectRepository(db, ctx).get_accessible(project_id, for_update=True)
    service.unassign_user(db, ctx, project, user_id)
    db.commit()


# --- Budgets ---------------------------------------------------------------------------------


@router.get("/{project_id}/budget", response_model=BudgetOut)
def get_project_budget(project_id: uuid.UUID, ctx: CanReadBudget, db: DbSession) -> BudgetOut:
    project = ProjectRepository(db, ctx).get_accessible(project_id)
    lines = service.current_budget(db, ctx, project.id)
    total = quantize_amount(sum((ln.budget.budget_amount for ln in lines), Decimal("0")))
    return BudgetOut(
        project_id=project.id,
        currency=lines[0].budget.currency if lines else None,
        total_budget=total,
        lines=[_line_out(ln) for ln in lines],
    )


@router.get("/{project_id}/budget/history", response_model=list[BudgetLineOut])
def get_project_budget_history(
    project_id: uuid.UUID,
    ctx: CanReadBudget,
    db: DbSession,
    cost_code_id: uuid.UUID | None = None,
) -> list[BudgetLineOut]:
    project = ProjectRepository(db, ctx).get_accessible(project_id)
    return [_line_out(ln) for ln in service.budget_history(db, ctx, project.id, cost_code_id)]


@router.post(
    "/{project_id}/budget-revisions",
    response_model=BudgetLineOut,
    status_code=status.HTTP_201_CREATED,
)
def revise_project_budget(
    project_id: uuid.UUID, body: BudgetRevisionCreate, ctx: CanManageBudget, db: DbSession
) -> BudgetLineOut:
    project = ProjectRepository(db, ctx).get_accessible(project_id, for_update=True)
    ensure_open_for_budgeting(project)
    line = service.revise_budget(
        db,
        ctx,
        project,
        cost_code_id=body.cost_code_id,
        amount=body.budget_amount,
        effective_date=body.effective_date,
        reason=body.reason,
    )
    db.commit()
    return _line_out(line)
