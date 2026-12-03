from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class RequisitionStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    NEEDS_INFORMATION = "needs_information"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    SOURCING = "sourcing"
    CONVERTED = "converted"
    CANCELLED = "cancelled"


class Requisition(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "requisitions"
    __table_args__ = (
        UniqueConstraint("organization_id", "requisition_number"),
        UniqueConstraint("organization_id", "id", name="uq_requisitions_org_id"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            name="fk_requisitions_org_project",
        ),
        Index("ix_requisitions_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    requisition_number: Mapped[str] = mapped_column(String(40))
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    requested_by_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    needed_by_date: Mapped[date | None] = mapped_column(Date)
    delivery_location: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[RequisitionStatus] = mapped_column(
        str_enum(RequisitionStatus, "requisition_status"), default=RequisitionStatus.DRAFT
    )
    justification: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    information_request: Mapped[str | None] = mapped_column(Text)
    status_reason: Mapped[str | None] = mapped_column(Text)
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    selected_quotation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    version: Mapped[int] = mapped_column(Integer, default=1)


class RequisitionLine(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "requisition_line_items"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_requisition_lines_org_id"),
        UniqueConstraint("requisition_id", "line_number", deferrable=True, initially="DEFERRED"),
        ForeignKeyConstraint(
            ["organization_id", "requisition_id"],
            ["requisitions.organization_id", "requisitions.id"],
            name="fk_requisition_lines_org_requisition",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "material_id"],
            ["materials.organization_id", "materials.id"],
            name="fk_requisition_lines_org_material",
        ),
        ForeignKeyConstraint(
            ["organization_id", "cost_code_id"],
            ["cost_codes.organization_id", "cost_codes.id"],
            name="fk_requisition_lines_org_cost_code",
        ),
        CheckConstraint("quantity > 0", name="qty_positive"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    requisition_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    line_number: Mapped[int] = mapped_column(Integer)
    material_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    description: Mapped[str] = mapped_column(String(500))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    unit_of_measure: Mapped[str] = mapped_column(String(20))
    estimated_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    cost_code_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    specifications_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    notes: Mapped[str | None] = mapped_column(Text)
