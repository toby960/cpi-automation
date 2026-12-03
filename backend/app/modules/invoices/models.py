from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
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


class InvoiceStatus(StrEnum):
    RECEIVED = "received"
    EXTRACTING = "extracting"
    NEEDS_REVIEW = "needs_review"
    MATCHING = "matching"
    EXCEPTION = "exception"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    READY_FOR_EXPORT = "ready_for_export"
    EXPORTED = "exported"
    REJECTED = "rejected"
    VOID = "void"


class MatchType(StrEnum):
    TWO_WAY = "two_way"
    THREE_WAY = "three_way"
    NON_PO = "non_po"


class MatchStatus(StrEnum):
    PENDING = "pending"
    MATCHED = "matched"
    EXCEPTION = "exception"
    MANUALLY_APPROVED = "manually_approved"


# Invoices in these states count toward "previously billed" on a PO line.
BILLABLE_STATUSES = (
    InvoiceStatus.MATCHING,
    InvoiceStatus.EXCEPTION,
    InvoiceStatus.PENDING_APPROVAL,
    InvoiceStatus.APPROVED,
    InvoiceStatus.READY_FOR_EXPORT,
    InvoiceStatus.EXPORTED,
)
EDITABLE_STATUSES = (
    InvoiceStatus.RECEIVED,
    InvoiceStatus.NEEDS_REVIEW,
    InvoiceStatus.MATCHING,
    InvoiceStatus.EXCEPTION,
    InvoiceStatus.PENDING_APPROVAL,
)


class Invoice(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_invoices_org_id"),
        # One invoice per source document.
        UniqueConstraint("organization_id", "source_document_id"),
        Index("ix_invoices_org_status", "organization_id", "status"),
        Index(
            "ix_invoices_dup_lookup", "organization_id", "vendor_id", "invoice_number_normalized"
        ),
        ForeignKeyConstraint(
            ["organization_id", "vendor_id"],
            ["vendors.organization_id", "vendors.id"],
            name="fk_invoices_org_vendor",
        ),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            name="fk_invoices_org_project",
        ),
        ForeignKeyConstraint(
            ["organization_id", "purchase_order_id"],
            ["purchase_orders.organization_id", "purchase_orders.id"],
            name="fk_invoices_org_po",
        ),
        ForeignKeyConstraint(
            ["organization_id", "source_document_id"],
            ["documents.organization_id", "documents.id"],
            name="fk_invoices_org_document",
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    invoice_number: Mapped[str] = mapped_column(String(100))
    invoice_number_normalized: Mapped[str] = mapped_column(String(100))
    vendor_name_extracted: Mapped[str | None] = mapped_column(String(300))
    purchase_order_number_extracted: Mapped[str | None] = mapped_column(String(100))
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    invoice_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    currency: Mapped[str] = mapped_column(CHAR(3))
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    shipping_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    status: Mapped[InvoiceStatus] = mapped_column(
        str_enum(InvoiceStatus, "invoice_status"), default=InvoiceStatus.RECEIVED
    )
    status_reason: Mapped[str | None] = mapped_column(Text)
    non_po_confirmed: Mapped[bool] = mapped_column(default=False)
    duplicate_of_invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    external_accounting_id: Mapped[str | None] = mapped_column(String(100))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    version: Mapped[int] = mapped_column(Integer, default=1)


class InvoiceLine(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "invoice_line_items"
    __table_args__ = (
        UniqueConstraint("invoice_id", "line_number", deferrable=True, initially="DEFERRED"),
        ForeignKeyConstraint(
            ["organization_id", "invoice_id"],
            ["invoices.organization_id", "invoices.id"],
            name="fk_invoice_lines_org_invoice",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "purchase_order_line_id"],
            ["purchase_order_lines.organization_id", "purchase_order_lines.id"],
            name="fk_invoice_lines_org_po_line",
        ),
        ForeignKeyConstraint(
            ["organization_id", "material_id"],
            ["materials.organization_id", "materials.id"],
            name="fk_invoice_lines_org_material",
        ),
        ForeignKeyConstraint(
            ["organization_id", "cost_code_id"],
            ["cost_codes.organization_id", "cost_codes.id"],
            name="fk_invoice_lines_org_cost_code",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    line_number: Mapped[int] = mapped_column(Integer)
    purchase_order_line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    material_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    description: Mapped[str] = mapped_column(String(500))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    unit_of_measure: Mapped[str | None] = mapped_column(String(20))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    tax_code: Mapped[str | None] = mapped_column(String(30))
    cost_code_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class InvoiceMatch(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One evaluation of the matching policy. Append-only: re-matching adds a row,
    and ``evidence_json`` holds every input so the result can be reproduced."""

    __tablename__ = "invoice_matches"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "invoice_id"],
            ["invoices.organization_id", "invoices.id"],
            name="fk_invoice_matches_org_invoice",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    match_type: Mapped[MatchType] = mapped_column(str_enum(MatchType, "match_type"))
    status: Mapped[MatchStatus] = mapped_column(str_enum(MatchStatus, "match_status"))
    quantity_variance_json: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    price_variance_json: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    total_variance: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    tolerance_policy_version: Mapped[str] = mapped_column(String(80))
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    evaluated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
