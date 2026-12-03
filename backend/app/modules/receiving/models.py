from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class DeliveryStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    CONFIRMED = "confirmed"
    DISPUTED = "disputed"  # still counts as received until reversed (A-09)
    REVERSED = "reversed"  # excluded from all quantities; history kept


COUNTED_STATUSES = (DeliveryStatus.CONFIRMED, DeliveryStatus.DISPUTED)


class DeliveryRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "delivery_records"
    __table_args__ = (
        UniqueConstraint("organization_id", "delivery_number"),
        UniqueConstraint("organization_id", "id", name="uq_delivery_records_org_id"),
        ForeignKeyConstraint(
            ["organization_id", "purchase_order_id"],
            ["purchase_orders.organization_id", "purchase_orders.id"],
            name="fk_deliveries_org_po",
        ),
        ForeignKeyConstraint(
            ["organization_id", "vendor_id"],
            ["vendors.organization_id", "vendors.id"],
            name="fk_deliveries_org_vendor",
        ),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            name="fk_deliveries_org_project",
        ),
        ForeignKeyConstraint(
            ["organization_id", "source_document_id"],
            ["documents.organization_id", "documents.id"],
            name="fk_deliveries_org_document",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    delivery_number: Mapped[str] = mapped_column(String(40))
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    received_by_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[DeliveryStatus] = mapped_column(
        str_enum(DeliveryStatus, "delivery_status"), default=DeliveryStatus.CONFIRMED
    )
    delivery_location: Mapped[str | None] = mapped_column(String(300))
    carrier_reference: Mapped[str | None] = mapped_column(String(100))
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    notes: Mapped[str | None] = mapped_column(Text)
    status_reason: Mapped[str | None] = mapped_column(Text)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class DeliveryLine(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "delivery_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "delivery_record_id"],
            ["delivery_records.organization_id", "delivery_records.id"],
            name="fk_delivery_lines_org_delivery",
        ),
        ForeignKeyConstraint(
            ["organization_id", "purchase_order_line_id"],
            ["purchase_order_lines.organization_id", "purchase_order_lines.id"],
            name="fk_delivery_lines_org_po_line",
        ),
        CheckConstraint(
            "quantity_delivered >= 0 AND quantity_accepted >= 0 AND quantity_damaged >= 0 "
            "AND quantity_rejected >= 0",
            name="quantities_non_negative",
        ),
        CheckConstraint(
            "quantity_accepted + quantity_damaged + quantity_rejected <= quantity_delivered",
            name="outcomes_within_delivered",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    delivery_record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    purchase_order_line_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    quantity_delivered: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    quantity_accepted: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    quantity_damaged: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    quantity_rejected: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    unit_of_measure: Mapped[str] = mapped_column(String(20))
    condition_notes: Mapped[str | None] = mapped_column(Text)
    over_receipt_reason: Mapped[str | None] = mapped_column(Text)
