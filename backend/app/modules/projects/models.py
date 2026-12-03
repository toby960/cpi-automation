from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CHAR,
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
from sqlalchemy.dialects.postgresql import CITEXT, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class ProjectStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    ON_HOLD = "on_hold"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class Project(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("organization_id", "project_code"),
        # Target for composite tenant FKs from child tables (D-10).
        UniqueConstraint("organization_id", "id", name="uq_projects_org_id"),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date", name="dates_ordered"
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT"), index=True
    )
    project_code: Mapped[str] = mapped_column(CITEXT)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    customer_name: Mapped[str | None] = mapped_column(String(200))
    site_address_line1: Mapped[str | None] = mapped_column(String(200))
    site_address_line2: Mapped[str | None] = mapped_column(String(200))
    site_city: Mapped[str | None] = mapped_column(String(100))
    site_state: Mapped[str | None] = mapped_column(String(50))
    site_postal_code: Mapped[str | None] = mapped_column(String(20))
    site_country: Mapped[str] = mapped_column(CHAR(2), default="US")
    project_manager_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    status: Mapped[ProjectStatus] = mapped_column(
        str_enum(ProjectStatus, "project_status"), default=ProjectStatus.DRAFT
    )
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    version: Mapped[int] = mapped_column(Integer, default=1)


class ProjectAssignment(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Grants a project-scoped user (PM, site supervisor) access to one project."""

    __tablename__ = "project_assignments"
    __table_args__ = (
        UniqueConstraint("project_id", "user_id"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            name="fk_project_assignments_org_project",
            ondelete="CASCADE",
        ),
        Index("ix_project_assignments_org_user", "organization_id", "user_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class ProjectBudget(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Insert-only budget fact. A revision is a new row with version + 1; a DB
    trigger rejects UPDATE/DELETE so history cannot be overwritten."""

    __tablename__ = "project_budgets"
    __table_args__ = (
        UniqueConstraint("organization_id", "project_id", "cost_code_id", "version"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            name="fk_project_budgets_org_project",
        ),
        ForeignKeyConstraint(
            ["organization_id", "cost_code_id"],
            ["cost_codes.organization_id", "cost_codes.id"],
            name="fk_project_budgets_org_cost_code",
        ),
        CheckConstraint("budget_amount >= 0", name="amount_non_negative"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    cost_code_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    budget_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(CHAR(3))
    effective_date: Mapped[date] = mapped_column(Date)
    version: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
