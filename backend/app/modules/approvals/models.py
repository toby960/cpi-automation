from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class ApprovalEntity(StrEnum):
    PURCHASE_ORDER = "purchase_order"
    INVOICE = "invoice"
    REQUISITION = "requisition"


class RequestStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class StepStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    SKIPPED = "skipped"
    REASSIGNED = "reassigned"


class ApprovalPolicy(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Versioned policy. An edit inserts version + 1 and deactivates the old row,
    so requests keep pointing at exactly the rules that applied to them."""

    __tablename__ = "approval_policies"
    __table_args__ = (
        UniqueConstraint("organization_id", "policy_key", "version"),
        Index("ix_approval_policies_active", "organization_id", "document_type", "active"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    policy_key: Mapped[str] = mapped_column(String(80))  # stable identity across versions
    name: Mapped[str] = mapped_column(String(200))
    document_type: Mapped[ApprovalEntity] = mapped_column(
        str_enum(ApprovalEntity, "approval_entity")
    )
    priority: Mapped[int] = mapped_column(Integer)  # lower = evaluated first
    conditions_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    steps_json: Mapped[list[Any]] = mapped_column(JSONB)
    due_hours: Mapped[int] = mapped_column(Integer, default=48)
    active: Mapped[bool] = mapped_column(default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class ApprovalRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_approval_requests_org_id"),
        Index("ix_approval_requests_entity", "organization_id", "entity_type", "entity_id"),
        Index("ix_approval_requests_status", "organization_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    entity_type: Mapped[ApprovalEntity] = mapped_column(str_enum(ApprovalEntity, "approval_entity"))
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    entity_revision: Mapped[int] = mapped_column(Integer, default=1)
    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("approval_policies.id", ondelete="RESTRICT")
    )
    policy_version: Mapped[int] = mapped_column(Integer)
    policy_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3))
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Users barred from deciding (requester, people who edited the data): SoD (§5.7).
    excluded_user_ids_json: Mapped[list[str]] = mapped_column(JSONB, default=list)
    status: Mapped[RequestStatus] = mapped_column(
        str_enum(RequestStatus, "approval_request_status"), default=RequestStatus.PENDING
    )
    current_step: Mapped[int | None] = mapped_column(Integer)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome_reason: Mapped[str | None] = mapped_column(Text)


class ApprovalStep(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One approval slot. Rows sharing a step_number are parallel (all required)."""

    __tablename__ = "approval_steps"
    __table_args__ = (Index("ix_approval_steps_request", "approval_request_id", "step_number"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    approval_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("approval_requests.id", ondelete="RESTRICT")
    )
    step_number: Mapped[int] = mapped_column(Integer)
    slot: Mapped[int] = mapped_column(Integer, default=0)  # parallel slot within the step
    approver_roles_json: Mapped[list[str]] = mapped_column(JSONB)  # any of these roles
    project_scoped: Mapped[bool] = mapped_column(default=False)
    approver_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[StepStatus] = mapped_column(
        str_enum(StepStatus, "approval_step_status"), default=StepStatus.PENDING
    )
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_role: Mapped[str | None] = mapped_column(String(40))
    decision_comment: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reassigned_from_step_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
