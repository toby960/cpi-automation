from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import StringConstraints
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
from app.modules.materials.models import Material

router = APIRouter(prefix="/materials", tags=["materials"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.MATERIALS_READ))]
CanManage = Annotated[OrgContext, Depends(require(Permission.MATERIALS_MANAGE))]

Unit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]


class MaterialRepository(TenantRepository[Material]):
    model = Material
    entity_label = "Material"


class MaterialCreate(RequestModel):
    sku_or_code: Code
    name: Name
    description: LongText | None = None
    category: ShortText | None = None
    default_unit: Unit
    active: bool = True


class MaterialUpdate(PatchModel):
    sku_or_code: Code | None = None
    name: Name | None = None
    description: LongText | None = None
    category: ShortText | None = None
    default_unit: Unit | None = None
    active: bool | None = None


class MaterialOut(ResponseModel):
    id: uuid.UUID
    sku_or_code: str
    name: str
    description: str | None
    category: str | None
    default_unit: str
    active: bool
    version: int
    created_at: datetime
    updated_at: datetime


def _snapshot(m: Material) -> dict[str, Any]:
    return {
        "sku_or_code": m.sku_or_code,
        "name": m.name,
        "category": m.category,
        "default_unit": m.default_unit,
        "active": m.active,
    }


@router.get("", response_model=Page[MaterialOut])
def list_materials(
    ctx: CanRead,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Query(max_length=100)] = None,
    category: Annotated[str | None, Query(max_length=100)] = None,
    active: bool | None = None,
) -> Page[MaterialOut]:
    stmt = MaterialRepository(db, ctx).scoped_select()
    if q:
        term = f"%{escape_like(q)}%"
        stmt = stmt.where(or_(Material.sku_or_code.ilike(term), Material.name.ilike(term)))
    if category:
        stmt = stmt.where(Material.category == category)
    if active is not None:
        stmt = stmt.where(Material.active.is_(active))
    stmt = apply_sort(
        stmt,
        params.sort,
        {"sku_or_code": Material.sku_or_code, "name": Material.name, "category": Material.category},
        [Material.name, Material.id],
    )
    items, total = paginate(db, stmt, params)
    return Page(
        items=[MaterialOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.post("", response_model=MaterialOut, status_code=status.HTTP_201_CREATED)
def create_material(body: MaterialCreate, ctx: CanManage, db: DbSession) -> MaterialOut:
    material = MaterialRepository(db, ctx).add(Material(**body.model_dump()))
    flush_or_conflict(db, f"Material code '{body.sku_or_code}' already exists")
    record_audit(
        db,
        ctx=ctx,
        action="material.created",
        entity_type="material",
        entity_id=material.id,
        after=_snapshot(material),
    )
    db.commit()
    return MaterialOut.model_validate(material)


@router.get("/{material_id}", response_model=MaterialOut)
def get_material(material_id: uuid.UUID, ctx: CanRead, db: DbSession) -> MaterialOut:
    return MaterialOut.model_validate(MaterialRepository(db, ctx).get(material_id))


@router.patch("/{material_id}", response_model=MaterialOut)
def update_material(
    material_id: uuid.UUID, body: MaterialUpdate, ctx: CanManage, db: DbSession
) -> MaterialOut:
    material = MaterialRepository(db, ctx).get(material_id, for_update=True)
    check_version(material.version, body.version)
    changes = body.changes()
    reject_nulls(changes, ["sku_or_code", "name", "default_unit", "active"])
    before, after = apply_changes(material, changes)
    if after:
        flush_or_conflict(db, f"Material code '{material.sku_or_code}' already exists")
        record_audit(
            db,
            ctx=ctx,
            action="material.updated",
            entity_type="material",
            entity_id=material.id,
            before=before,
            after=after,
        )
    db.commit()
    db.refresh(material)
    return MaterialOut.model_validate(material)
