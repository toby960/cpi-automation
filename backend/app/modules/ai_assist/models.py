"""AI suggestion records and learned supplier wording (AI_OPPORTUNITIES_PLAN.md §3.2, §2.7)."""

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
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class SuggestionStatus(StrEnum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPIRED = "expired"  # the record changed since it was proposed
    # A model call whose answer was not shown: no fit, failed validation, quoted a number
    # not in the evidence, dropped a fact. Kept so every paid call is counted (cap, cost).
    DISCARDED = "discarded"


class SuggestionSource(StrEnum):
    RULES = "rules"  # deterministic similarity, no model call
    ALIAS = "alias"  # wording a person confirmed earlier (vendor_materials)
    AI = "ai"  # a model call (mock or real provider)


class AISuggestion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One piece of advice shown to a person. It changes nothing by itself: accepting
    it calls the normal, audited service (e.g. an invoice correction), as that person."""

    __tablename__ = "ai_suggestions"
    __table_args__ = (
        Index("ix_ai_suggestions_entity", "organization_id", "entity_type", "entity_id"),
        Index("ix_ai_suggestions_org_created", "organization_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    feature: Mapped[str] = mapped_column(String(40))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    target_key: Mapped[str] = mapped_column(String(100))  # e.g. an invoice line id, "vendor"
    entity_version: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[SuggestionSource] = mapped_column(
        str_enum(SuggestionSource, "ai_suggestion_source")
    )
    provider: Mapped[str | None] = mapped_column(String(40))
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(60))
    input_refs_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    output_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[SuggestionStatus] = mapped_column(
        str_enum(SuggestionStatus, "ai_suggestion_status"), default=SuggestionStatus.PROPOSED
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)


class VendorMaterial(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """How a supplier words an item we buy (CLAUDE.md §4.3 vendor_materials).

    Written only when a person confirms a line match. Historical context, not a price
    agreement: ``last_known_unit_price`` is never used to approve anything."""

    __tablename__ = "vendor_materials"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "vendor_id",
            "description_normalized",
            "internal_description_normalized",
            name="uq_vendor_materials_wording",
        ),
        ForeignKeyConstraint(
            ["organization_id", "vendor_id"],
            ["vendors.organization_id", "vendors.id"],
            name="fk_vendor_materials_vendor_same_org",
            ondelete="RESTRICT",
        ),
        Index("ix_vendor_materials_lookup", "organization_id", "vendor_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    material_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    vendor_description: Mapped[str] = mapped_column(String(500))
    description_normalized: Mapped[str] = mapped_column(String(500))
    internal_description: Mapped[str] = mapped_column(String(500))
    internal_description_normalized: Mapped[str] = mapped_column(String(500))
    last_known_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    currency: Mapped[str | None] = mapped_column(CHAR(3))
    last_price_date: Mapped[date | None] = mapped_column(Date)
    times_confirmed: Mapped[int] = mapped_column(Integer, default=1)
