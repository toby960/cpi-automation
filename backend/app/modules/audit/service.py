"""Audit writer. Call inside the same transaction as the change being audited,
so the business change and its audit record commit (or roll back) together."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import request_id_var
from app.core.money import to_json_safe
from app.core.redaction import redact
from app.core.tenancy import OrgContext
from app.modules.audit.models import ActorType, AuditLog


def _snapshot(data: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if data is None:
        return None
    encoded: dict[str, Any] = to_json_safe(dict(data))
    result: dict[str, Any] = redact(encoded)
    return result


def record_audit(
    session: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    ctx: OrgContext | None = None,
    organization_id: uuid.UUID | None = None,
    actor_type: ActorType = ActorType.USER,
    actor_id: uuid.UUID | None = None,
    before: Mapping[str, Any] | None = None,
    after: Mapping[str, Any] | None = None,
    reason: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        # Wall-clock time per row: the column default now() is the *transaction* start, which
        # would give every event of one transaction the same timestamp and scramble timelines.
        created_at=datetime.now(UTC),
        organization_id=ctx.organization_id if ctx else organization_id,
        actor_type=actor_type,
        actor_id=ctx.user_id if ctx and actor_id is None else actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before_json=_snapshot(before),
        after_json=_snapshot(after),
        reason=reason,
        request_id=request_id_var.get(),
    )
    session.add(entry)
    return entry


def changed_fields(
    before: Mapping[str, Any], after: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return only the keys whose values differ, for compact before/after audit rows."""
    keys = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    return {k: before.get(k) for k in keys}, {k: after.get(k) for k in keys}
