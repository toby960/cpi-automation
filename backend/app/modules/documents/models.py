from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class DocumentType(StrEnum):
    INVOICE = "invoice"
    PURCHASE_ORDER = "purchase_order"
    QUOTATION = "quotation"
    DELIVERY_TICKET = "delivery_ticket"
    RECEIPT = "receipt"
    CREDIT_NOTE = "credit_note"
    OTHER = "other"


class SourceChannel(StrEnum):
    WEB_UPLOAD = "web_upload"
    EMAIL = "email"
    API = "api"
    MOBILE = "mobile"
    INTEGRATION = "integration"


class ProcessingStatus(StrEnum):
    UPLOADED = "uploaded"
    QUEUED = "queued"
    PROCESSING = "processing"
    EXTRACTED = "extracted"
    NEEDS_REVIEW = "needs_review"
    COMPLETED = "completed"
    FAILED = "failed"


class ReviewStatus(StrEnum):
    PENDING_REVIEW = "pending_review"  # machine result awaiting a human
    ACCEPTED = "accepted"  # human confirmed (possibly with corrections)
    REJECTED = "rejected"  # human marked the document unusable
    SUPERSEDED = "superseded"  # a newer extraction replaced this one


class Document(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Metadata for an immutable stored file (bytes live in object storage)."""

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_documents_org_id"),
        # One stored copy per identical file per organization.
        UniqueConstraint("organization_id", "checksum_sha256"),
        Index("ix_documents_org_status", "organization_id", "processing_status"),
        CheckConstraint("file_size > 0", name="file_size_positive"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    document_type: Mapped[DocumentType] = mapped_column(str_enum(DocumentType, "document_type"))
    original_filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    file_size: Mapped[int] = mapped_column(BigInteger)
    storage_provider: Mapped[str] = mapped_column(String(30))
    storage_key: Mapped[str] = mapped_column(String(200), unique=True)
    checksum_sha256: Mapped[str] = mapped_column(String(64))
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    source_channel: Mapped[SourceChannel] = mapped_column(str_enum(SourceChannel, "source_channel"))
    processing_status: Mapped[ProcessingStatus] = mapped_column(
        str_enum(ProcessingStatus, "processing_status"), default=ProcessingStatus.UPLOADED
    )
    last_error_safe: Mapped[str | None] = mapped_column(String(500))
    related_entity_type: Mapped[str | None] = mapped_column(String(60))
    related_entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class DocumentExtraction(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One extraction attempt or human revision. Rows are never edited in place,
    except for review_status bookkeeping (pending_review -> superseded/accepted)."""

    __tablename__ = "document_extractions"
    __table_args__ = (
        UniqueConstraint("document_id", "extraction_version"),
        ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["documents.organization_id", "documents.id"],
            name="fk_document_extractions_org_document",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    extraction_version: Mapped[int] = mapped_column(Integer)
    based_on_extraction_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    provider: Mapped[str] = mapped_column(String(40))  # mock | openai | human_review
    model: Mapped[str | None] = mapped_column(String(100))
    schema_version: Mapped[str] = mapped_column(String(40))
    extracted_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    confidence_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    validation_errors_json: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    warnings_json: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    review_reasons_json: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    source_text: Mapped[str | None] = mapped_column(Text)  # untrusted; never logged
    review_status: Mapped[ReviewStatus] = mapped_column(
        str_enum(ReviewStatus, "review_status"), default=ReviewStatus.PENDING_REVIEW
    )
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_usage_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
