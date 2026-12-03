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


class POStatus(StrEnum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    SENT = "sent"
    ACKNOWLEDGED = "acknowledged"
    PARTIALLY_RECEIVED = "partially_received"
    FULLY_RECEIVED = "fully_received"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class PurchaseOrder(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("organization_id", "po_number"),
        UniqueConstraint("organization_id", "id", name="uq_purchase_orders_org_id"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            name="fk_purchase_orders_org_project",
        ),
        ForeignKeyConstraint(
            ["organization_id", "vendor_id"],
            ["vendors.organization_id", "vendors.id"],
            name="fk_purchase_orders_org_vendor",
        ),
        Index("ix_purchase_orders_org_status", "organization_id", "status"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
        CheckConstraint(
            "subtotal >= 0 AND tax_amount >= 0 AND shipping_amount >= 0",
            name="amounts_non_negative",
        ),
        CheckConstraint(
            "total_amount = subtotal + tax_amount + shipping_amount", name="total_reconciles"
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    po_number: Mapped[str] = mapped_column(String(40))
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    requisition_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    selected_quotation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[POStatus] = mapped_column(
        str_enum(POStatus, "po_status"), default=POStatus.DRAFT
    )
    order_date: Mapped[date] = mapped_column(Date)
    expected_delivery_date: Mapped[date | None] = mapped_column(Date)
    delivery_address: Mapped[str | None] = mapped_column(Text)
    currency: Mapped[str] = mapped_column(CHAR(3))
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    shipping_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    payment_terms: Mapped[str | None] = mapped_column(String(50))
    notes: Mapped[str | None] = mapped_column(Text)
    # Revision increases with every controlled change after approval (change order).
    revision: Mapped[int] = mapped_column(Integer, default=1)
    sent_revision: Mapped[int | None] = mapped_column(Integer)  # last revision sent to vendor
    approval_policy_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    vendor_reference: Mapped[str | None] = mapped_column(String(100))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_reason: Mapped[str | None] = mapped_column(Text)
    external_accounting_id: Mapped[str | None] = mapped_column(String(100))
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    version: Mapped[int] = mapped_column(Integer, default=1)  # optimistic concurrency


class PurchaseOrderLine(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "purchase_order_lines"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_purchase_order_lines_org_id"),
        # Deferred so lines can be renumbered within one transaction.
        UniqueConstraint("purchase_order_id", "line_number", deferrable=True, initially="DEFERRED"),
        ForeignKeyConstraint(
            ["organization_id", "purchase_order_id"],
            ["purchase_orders.organization_id", "purchase_orders.id"],
            name="fk_po_lines_org_po",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "material_id"],
            ["materials.organization_id", "materials.id"],
            name="fk_po_lines_org_material",
        ),
        ForeignKeyConstraint(
            ["organization_id", "cost_code_id"],
            ["cost_codes.organization_id", "cost_codes.id"],
            name="fk_po_lines_org_cost_code",
        ),
        CheckConstraint("quantity_ordered > 0", name="qty_positive"),
        CheckConstraint(
            "quantity_cancelled >= 0 AND quantity_cancelled <= quantity_ordered",
            name="cancelled_within_ordered",
        ),
        CheckConstraint("unit_price >= 0", name="price_non_negative"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    line_number: Mapped[int] = mapped_column(Integer)
    material_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    requisition_line_item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    description: Mapped[str] = mapped_column(String(500))
    quantity_ordered: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    quantity_cancelled: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    unit_of_measure: Mapped[str] = mapped_column(String(20))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    cost_code_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    tax_code: Mapped[str | None] = mapped_column(String(30))
    expected_delivery_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)


class PurchaseOrderVersion(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Immutable snapshot of a PO revision taken before a controlled change."""

    __tablename__ = "purchase_order_versions"
    __table_args__ = (
        UniqueConstraint("purchase_order_id", "revision"),
        ForeignKeyConstraint(
            ["organization_id", "purchase_order_id"],
            ["purchase_orders.organization_id", "purchase_orders.id"],
            name="fk_po_versions_org_po",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    revision: Mapped[int] = mapped_column(Integer)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    change_reason: Mapped[str] = mapped_column(Text)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class PurchaseOrderApproval(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One approval decision for one PO revision. Append-only."""

    __tablename__ = "purchase_order_approvals"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "purchase_order_id"],
            ["purchase_orders.organization_id", "purchase_orders.id"],
            name="fk_po_approvals_org_po",
        ),
        UniqueConstraint("purchase_order_id", "revision", "approver_user_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    step_index: Mapped[int | None] = mapped_column(Integer)
    approver_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    approver_role: Mapped[str] = mapped_column(String(40))
    decision: Mapped[ApprovalDecision] = mapped_column(
        str_enum(ApprovalDecision, "approval_decision")
    )
    comment: Mapped[str | None] = mapped_column(Text)
    policy_version: Mapped[str] = mapped_column(String(60))
    amount_at_decision: Mapped[Decimal] = mapped_column(Numeric(18, 2))
