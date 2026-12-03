"""Accounting integration records (CLAUDE.md §4.10).

* ``IntegrationConnection``: the organization's accounting connection and its mode.
* ``IntegrationSyncEvent``: one outbound bill per invoice, keyed by an idempotency key
  that is reused on every retry so the provider can be reconciled before re-creating.
* ``MockAccountingBill``: a development/test stand-in for the external system. It is
  deliberately *not* idempotent itself, so tests prove our reconciliation prevents
  duplicate bills rather than relying on the provider.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class ConnectionStatus(StrEnum):
    ACTIVE = "active"
    ERROR = "error"
    DISABLED = "disabled"


class SyncStatus(StrEnum):
    PENDING = "pending"  # queued, not yet attempted
    SENDING = "sending"  # an attempt is in flight
    UNKNOWN = "unknown"  # an attempt timed out: must reconcile before creating again
    CONFIRMED = "confirmed"  # provider returned an external reference
    FAILED = "failed"  # provider rejected it (permanent); visible and retryable


ACTIVE_SYNC_STATUSES = (SyncStatus.PENDING, SyncStatus.SENDING, SyncStatus.UNKNOWN)


class IntegrationConnection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "integration_connections"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_integration_connections_org_id"),
        UniqueConstraint("organization_id", "kind"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(String(30))  # "accounting"
    provider: Mapped[str] = mapped_column(String(40))  # mock | csv | (quickbooks later)
    status: Mapped[ConnectionStatus] = mapped_column(
        str_enum(ConnectionStatus, "connection_status"), default=ConnectionStatus.ACTIVE
    )
    # Reference to a secret-manager entry; never the credential itself.
    encrypted_credentials_reference: Mapped[str | None] = mapped_column(String(200))
    configuration_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_safe: Mapped[str | None] = mapped_column(String(500))


class IntegrationSyncEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "integration_sync_events"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_integration_sync_events_org_id"),
        # One bill per entity, ever: the key is reused for every retry.
        UniqueConstraint("organization_id", "idempotency_key"),
        Index("ix_integration_sync_events_entity", "organization_id", "entity_type", "entity_id"),
        Index("ix_integration_sync_events_status", "organization_id", "status"),
        ForeignKeyConstraint(
            ["organization_id", "connection_id"],
            ["integration_connections.organization_id", "integration_connections.id"],
            name="fk_sync_events_org_connection",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    provider: Mapped[str] = mapped_column(String(40))
    operation: Mapped[str] = mapped_column(String(40))  # bill.create
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    status: Mapped[SyncStatus] = mapped_column(
        str_enum(SyncStatus, "sync_status"), default=SyncStatus.PENDING
    )
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    job_round: Mapped[int] = mapped_column(Integer, default=1)
    external_id: Mapped[str | None] = mapped_column(String(100))
    reconciled: Mapped[bool] = mapped_column(default=False)
    request_payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    last_error_safe: Mapped[str | None] = mapped_column(String(500))
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MockAccountingBill(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """What the mock 'external accounting system' holds. Not tenant business data."""

    __tablename__ = "mock_accounting_bills"
    __table_args__ = (Index("ix_mock_bills_key", "organization_id", "idempotency_key"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    idempotency_key: Mapped[str] = mapped_column(String(200))
    external_id: Mapped[str] = mapped_column(String(100), unique=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
