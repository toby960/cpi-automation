from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CHAR,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class RFQStatus(StrEnum):
    DRAFT = "draft"
    SENT = "sent"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class QuotationStatus(StrEnum):
    RECEIVED = "received"
    UNDER_REVIEW = "under_review"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPIRED = "expired"


class RFQ(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "rfqs"
    __table_args__ = (
        UniqueConstraint("organization_id", "rfq_number"),
        UniqueConstraint("organization_id", "id", name="uq_rfqs_org_id"),
        ForeignKeyConstraint(
            ["organization_id", "requisition_id"],
            ["requisitions.organization_id", "requisitions.id"],
            name="fk_rfqs_org_requisition",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    rfq_number: Mapped[str] = mapped_column(String(40))
    requisition_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    status: Mapped[RFQStatus] = mapped_column(
        str_enum(RFQStatus, "rfq_status"), default=RFQStatus.DRAFT
    )
    response_due_date: Mapped[date | None] = mapped_column(Date)
    subject: Mapped[str] = mapped_column(String(300))
    message_body: Mapped[str] = mapped_column(Text)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RFQRecipient(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "rfq_recipients"
    __table_args__ = (
        UniqueConstraint("rfq_id", "vendor_id"),
        ForeignKeyConstraint(
            ["organization_id", "rfq_id"],
            ["rfqs.organization_id", "rfqs.id"],
            name="fk_rfq_recipients_org_rfq",
        ),
        ForeignKeyConstraint(
            ["organization_id", "vendor_id"],
            ["vendors.organization_id", "vendors.id"],
            name="fk_rfq_recipients_org_vendor",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    rfq_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    contact_email: Mapped[str] = mapped_column(String(320))
    communication_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|sent|responded


class Quotation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "quotations"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_quotations_org_id"),
        UniqueConstraint("organization_id", "source_document_id"),
        ForeignKeyConstraint(
            ["organization_id", "requisition_id"],
            ["requisitions.organization_id", "requisitions.id"],
            name="fk_quotations_org_requisition",
        ),
        ForeignKeyConstraint(
            ["organization_id", "vendor_id"],
            ["vendors.organization_id", "vendors.id"],
            name="fk_quotations_org_vendor",
        ),
        ForeignKeyConstraint(
            ["organization_id", "rfq_id"],
            ["rfqs.organization_id", "rfqs.id"],
            name="fk_quotations_org_rfq",
        ),
        ForeignKeyConstraint(
            ["organization_id", "source_document_id"],
            ["documents.organization_id", "documents.id"],
            name="fk_quotations_org_document",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    requisition_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    rfq_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    quote_number: Mapped[str | None] = mapped_column(String(100))
    quote_date: Mapped[date | None] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(CHAR(3))
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    shipping_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    delivery_days: Mapped[int | None] = mapped_column(Integer)
    payment_terms: Mapped[str | None] = mapped_column(String(50))
    status: Mapped[QuotationStatus] = mapped_column(
        str_enum(QuotationStatus, "quotation_status"), default=QuotationStatus.RECEIVED
    )
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    extracted_data_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class QuotationLine(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "quotation_line_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "quotation_id"],
            ["quotations.organization_id", "quotations.id"],
            name="fk_quotation_lines_org_quotation",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "requisition_line_item_id"],
            ["requisition_line_items.organization_id", "requisition_line_items.id"],
            name="fk_quotation_lines_org_req_line",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    quotation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    line_number: Mapped[int] = mapped_column(Integer)
    requisition_line_item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    mapping: Mapped[str] = mapped_column(String(20), default="unmatched")  # how it was mapped
    description: Mapped[str] = mapped_column(String(500))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    unit_of_measure: Mapped[str | None] = mapped_column(String(20))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    lead_time: Mapped[str | None] = mapped_column(String(100))
    notes: Mapped[str | None] = mapped_column(Text)
