from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.crud import apply_changes, check_version, escape_like, flush_or_conflict
from app.core.database import get_db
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
from app.core.tenancy import OrgContext, TenantRepository
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import require
from app.modules.cost_codes.models import CostCode

router = APIRouter(prefix="/cost-codes", tags=["cost-codes"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.COST_CODES_READ))]
CanManage = Annotated[OrgContext, Depends(require(Permission.COST_CODES_MANAGE))]


class CostCodeRepository(TenantRepository[CostCode]):
    model = CostCode
    entity_label = "Cost code"


class CostCodeCreate(RequestModel):
    code: Code
    name: Name
    description: LongText | None = None
    category: ShortText | None = None
    active: bool = True


class CostCodeUpdate(PatchModel):
    code: Code | None = None
    name: Name | None = None
    description: LongText | None = None
    category: ShortText | None = None
    active: bool | None = None


class CostCodeOut(ResponseModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None
    category: str | None
    active: bool
    version: int
    created_at: datetime
    updated_at: datetime


def _snapshot(c: CostCode) -> dict[str, Any]:
    return {"code": c.code, "name": c.name, "category": c.category, "active": c.active}


@router.get("", response_model=Page[CostCodeOut])
def list_cost_codes(
    ctx: CanRead,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Query(max_length=100)] = None,
    active: bool | None = None,
) -> Page[CostCodeOut]:
    stmt = CostCodeRepository(db, ctx).scoped_select()
    if q:
        term = f"%{escape_like(q)}%"
        stmt = stmt.where(or_(CostCode.code.ilike(term), CostCode.name.ilike(term)))
    if active is not None:
        stmt = stmt.where(CostCode.active.is_(active))
    stmt = apply_sort(
        stmt,
        params.sort,
        {"code": CostCode.code, "name": CostCode.name, "category": CostCode.category},
        [CostCode.code, CostCode.id],
    )
    items, total = paginate(db, stmt, params)
    return Page(
        items=[CostCodeOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.post("", response_model=CostCodeOut, status_code=status.HTTP_201_CREATED)
def create_cost_code(body: CostCodeCreate, ctx: CanManage, db: DbSession) -> CostCodeOut:
    cost_code = CostCodeRepository(db, ctx).add(CostCode(**body.model_dump()))
    flush_or_conflict(db, f"Cost code '{body.code}' already exists")
    record_audit(
        db,
        ctx=ctx,
        action="cost_code.created",
        entity_type="cost_code",
        entity_id=cost_code.id,
        after=_snapshot(cost_code),
    )
    db.commit()
    return CostCodeOut.model_validate(cost_code)


@router.get("/{cost_code_id}", response_model=CostCodeOut)
def get_cost_code(cost_code_id: uuid.UUID, ctx: CanRead, db: DbSession) -> CostCodeOut:
    return CostCodeOut.model_validate(CostCodeRepository(db, ctx).get(cost_code_id))


@router.patch("/{cost_code_id}", response_model=CostCodeOut)
def update_cost_code(
    cost_code_id: uuid.UUID, body: CostCodeUpdate, ctx: CanManage, db: DbSession
) -> CostCodeOut:
    cost_code = CostCodeRepository(db, ctx).get(cost_code_id, for_update=True)
    check_version(cost_code.version, body.version)
    changes = body.changes()
    reject_nulls(changes, ["code", "name", "active"])
    before, after = apply_changes(cost_code, changes)
    if after:
        flush_or_conflict(db, f"Cost code '{cost_code.code}' already exists")
        record_audit(
            db,
            ctx=ctx,
            action="cost_code.updated",
            entity_type="cost_code",
            entity_id=cost_code.id,
            before=before,
            after=after,
        )
    db.commit()
    db.refresh(cost_code)
    return CostCodeOut.model_validate(cost_code)
