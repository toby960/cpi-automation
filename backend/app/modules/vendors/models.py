from __future__ import annotations

import uuid
from enum import StrEnum

from sqlalchemy import CHAR, CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import CITEXT, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class VendorStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class Vendor(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Supplier or subcontractor.

    Deliberately no bank details or tax identifiers in the MVP (CLAUDE.md §4.3):
    those need an encrypted, independently verified process.
    """

    __tablename__ = "vendors"
    __table_args__ = (
        UniqueConstraint("organization_id", "vendor_code"),
        UniqueConstraint("organization_id", "id", name="uq_vendors_org_id"),
        CheckConstraint("default_currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT"), index=True
    )
    vendor_code: Mapped[str] = mapped_column(CITEXT)
    legal_name: Mapped[str] = mapped_column(String(300))
    display_name: Mapped[str] = mapped_column(String(200))
    status: Mapped[VendorStatus] = mapped_column(
        str_enum(VendorStatus, "vendor_status"), default=VendorStatus.PENDING
    )
    contact_name: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    contact_phone: Mapped[str | None] = mapped_column(String(50))
    remit_to_address: Mapped[str | None] = mapped_column(Text)
    payment_terms: Mapped[str | None] = mapped_column(String(50))
    default_currency: Mapped[str] = mapped_column(CHAR(3), default="USD")
    approved_vendor: Mapped[bool] = mapped_column(default=False)
    external_accounting_id: Mapped[str | None] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer, default=1)
