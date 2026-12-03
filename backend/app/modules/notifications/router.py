from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import NotFoundError
from app.core.tenancy import OrgContext
from app.modules.auth.dependencies import OrgCtx
from app.modules.notifications.models import Notification

router = APIRouter(prefix="/notifications", tags=["notifications"])
DbSession = Annotated[Session, Depends(get_db)]


def _out(n: Notification) -> dict[str, Any]:
    return {
        "id": n.id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "link": n.link,
        "entity_type": n.entity_type,
        "entity_id": n.entity_id,
        "read_at": n.read_at,
        "created_at": n.created_at,
    }


def _mine(ctx: OrgContext) -> Any:
    return select(Notification).where(
        Notification.organization_id == ctx.organization_id, Notification.user_id == ctx.user_id
    )


@router.get("")
def list_notifications(
    ctx: OrgCtx, db: DbSession, unread_only: bool = False, limit: int = 30
) -> dict[str, Any]:
    stmt = _mine(ctx)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    items = db.scalars(stmt.order_by(Notification.created_at.desc()).limit(min(limit, 100)))
    unread = (
        db.scalar(
            select(func.count()).select_from(
                _mine(ctx).where(Notification.read_at.is_(None)).subquery()
            )
        )
        or 0
    )
    return {"items": [_out(n) for n in items], "unread": unread}


@router.post("/{notification_id}/read")
def mark_read(notification_id: uuid.UUID, ctx: OrgCtx, db: DbSession) -> dict[str, Any]:
    n = db.scalars(_mine(ctx).where(Notification.id == notification_id)).one_or_none()
    if n is None:
        raise NotFoundError("Notification not found")
    n.read_at = n.read_at or datetime.now(UTC)
    db.commit()
    return _out(n)


@router.post("/read-all")
def mark_all_read(ctx: OrgCtx, db: DbSession) -> dict[str, int]:
    result = db.execute(
        update(Notification)
        .where(
            Notification.organization_id == ctx.organization_id,
            Notification.user_id == ctx.user_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )
    db.commit()
    return {"updated": int(getattr(result, "rowcount", 0) or 0)}
