"""Idempotency-Key support for retryable creates (CLAUDE.md §0.3, §7).

A client that retries a POST with the same ``Idempotency-Key`` gets the original
response instead of a second record. Reusing a key with a *different* body is a
409. Keys are scoped to organization + user.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from fastapi import Header
from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func, select
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base, UUIDPrimaryKeyMixin
from app.core.errors import AppError, ConflictError
from app.core.tenancy import OrgContext

_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,100}$")


class IdempotencyKey(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("organization_id", "user_id", "key"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    key: Mapped[str] = mapped_column(String(100))
    endpoint: Mapped[str] = mapped_column(String(100))
    request_hash: Mapped[str] = mapped_column(String(64))
    response_status: Mapped[int] = mapped_column(Integer)
    response_body: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InvalidIdempotencyKeyError(AppError):
    status_code = 422
    code = "validation_error"


def idempotency_key_header(
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> str | None:
    if idempotency_key is not None and not _KEY_RE.match(idempotency_key):
        raise InvalidIdempotencyKeyError("Idempotency-Key must be 8-100 safe characters")
    return idempotency_key


def _hash(body: Any) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def run_idempotent(
    db: Session,
    ctx: OrgContext,
    key: str | None,
    endpoint: str,
    body: Any,
    create: Callable[[], dict[str, Any]],
    status_code: int = 201,
) -> tuple[dict[str, Any], bool]:
    """Returns (response_body, replayed). ``create`` must not commit; we commit
    the business change and the stored response together."""
    if key is None:
        result = create()
        db.commit()
        return result, False
    request_hash = _hash(body)
    existing = db.scalars(
        select(IdempotencyKey)
        .where(
            IdempotencyKey.organization_id == ctx.organization_id,
            IdempotencyKey.user_id == ctx.user_id,
            IdempotencyKey.key == key,
        )
        .with_for_update()
    ).one_or_none()
    if existing is not None:
        if existing.endpoint != endpoint or existing.request_hash != request_hash:
            raise ConflictError("This Idempotency-Key was already used for a different request")
        return existing.response_body, True
    result = create()
    db.add(
        IdempotencyKey(
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            key=key,
            endpoint=endpoint,
            request_hash=request_hash,
            response_status=status_code,
            response_body=result,
        )
    )
    db.commit()
    return result, False
