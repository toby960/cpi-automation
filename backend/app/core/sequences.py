"""Per-organization human-readable numbers (D-08): PO-2026-0001, DLV-2026-0001.

The counter row is locked (SELECT ... FOR UPDATE via an upsert) for the rest of
the caller's transaction, so concurrent creators never get the same number.
Gaps are possible if a transaction rolls back; numbers are never reused.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import ForeignKey, Integer, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base


class OrganizationSequence(Base):
    __tablename__ = "organization_sequences"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT"), primary_key=True
    )
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    last_value: Mapped[int] = mapped_column(Integer, default=0)


def next_number(db: Session, organization_id: uuid.UUID, prefix: str) -> str:
    year = datetime.now(UTC).year
    name = f"{prefix}-{year}"
    value = db.execute(
        text(
            """
            INSERT INTO organization_sequences (organization_id, name, last_value)
            VALUES (:org, :name, 1)
            ON CONFLICT (organization_id, name)
            DO UPDATE SET last_value = organization_sequences.last_value + 1
            RETURNING last_value
            """
        ),
        {"org": organization_id, "name": name},
    ).scalar_one()
    return f"{name}-{value:04d}"
