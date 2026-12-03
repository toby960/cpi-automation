from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class ExceptionSeverity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ExceptionStatus(StrEnum):
    OPEN = "open"
    ASSIGNED = "assigned"
    WAITING_EXTERNAL = "waiting_external"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


OPEN_STATUSES = (ExceptionStatus.OPEN, ExceptionStatus.ASSIGNED, ExceptionStatus.WAITING_EXTERNAL)


class WorkException(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A discrepancy or missing item that needs a person (CLAUDE.md §4.9).

    ``fingerprint`` identifies "the same problem" across re-evaluations, so
    re-running a match updates or clears exceptions instead of duplicating them.
    """

    __tablename__ = "exceptions"
    __table_args__ = (
        Index("ix_exceptions_org_status", "organization_id", "status"),
        Index("ix_exceptions_entity", "organization_id", "entity_type", "entity_id"),
        Index("ix_exceptions_fingerprint", "organization_id", "fingerprint"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    entity_type: Mapped[str] = mapped_column(String(60))
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    exception_type: Mapped[str] = mapped_column(String(60))
    fingerprint: Mapped[str] = mapped_column(String(200))
    severity: Mapped[ExceptionSeverity] = mapped_column(
        str_enum(ExceptionSeverity, "exception_severity")
    )
    status: Mapped[ExceptionStatus] = mapped_column(
        str_enum(ExceptionStatus, "exception_status"), default=ExceptionStatus.OPEN
    )
    blocking: Mapped[bool] = mapped_column(default=True)
    assigned_to_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text)
    recommended_action: Mapped[str | None] = mapped_column(Text)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    amount_at_risk: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_code: Mapped[str | None] = mapped_column(String(60))
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
