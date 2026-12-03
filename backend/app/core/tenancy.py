"""Organization (tenant) context and tenant-scoped data access.

Every business query must go through a ``TenantRepository`` (or explicitly
filter by ``ctx.organization_id``). The repository refuses to operate without
a context, and records from another organization are reported as *not found*
(D-11) so their existence is never disclosed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol, cast

from sqlalchemy import Select, select
from sqlalchemy.orm import Mapped, Session

from app.core.errors import NotFoundError, PermissionDeniedError
from app.core.permissions import PROJECT_SCOPED_ROLES, Permission, Role, has_permission


@dataclass(frozen=True, slots=True)
class OrgContext:
    organization_id: uuid.UUID
    user_id: uuid.UUID
    role: Role
    membership_id: uuid.UUID
    # Project IDs this user is assigned to (populated from Phase 2).
    project_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)

    def can(self, permission: Permission) -> bool:
        return has_permission(self.role, permission)

    def require(self, permission: Permission) -> None:
        if not self.can(permission):
            raise PermissionDeniedError("You do not have permission to perform this action")

    @property
    def is_project_scoped(self) -> bool:
        return self.role in PROJECT_SCOPED_ROLES and not self.can(Permission.PROJECTS_READ_ALL)


class TenantOwned(Protocol):
    id: Mapped[uuid.UUID]
    organization_id: Mapped[uuid.UUID]


class TenantRepository[M: TenantOwned]:
    """Base repository whose every query is constrained to ``ctx.organization_id``."""

    model: ClassVar[type[Any]]
    entity_label: ClassVar[str] = "Record"

    def __init__(self, session: Session, ctx: OrgContext) -> None:
        if not isinstance(ctx, OrgContext):
            raise TypeError("TenantRepository requires an OrgContext")
        self.session = session
        self.ctx = ctx

    def scoped_select(self) -> Select[tuple[M]]:
        return select(self.model).where(self.model.organization_id == self.ctx.organization_id)

    def find(self, entity_id: uuid.UUID) -> M | None:
        stmt = self.scoped_select().where(self.model.id == entity_id)
        return cast(M | None, self.session.scalars(stmt).one_or_none())

    def get(self, entity_id: uuid.UUID, *, for_update: bool = False) -> M:
        stmt = self.scoped_select().where(self.model.id == entity_id)
        if for_update:
            stmt = stmt.with_for_update()
        obj = self.session.scalars(stmt).one_or_none()
        if obj is None:
            raise NotFoundError(f"{self.entity_label} not found")
        return cast(M, obj)

    def add(self, obj: M) -> M:
        existing = getattr(obj, "organization_id", None)
        if existing is None:
            obj.organization_id = self.ctx.organization_id  # type: ignore[assignment]
        elif existing != self.ctx.organization_id:
            raise PermissionDeniedError("Cannot write a record for another organization")
        self.session.add(obj)
        return obj


def get_in_org[M](
    session: Session, model: type[M], organization_id: uuid.UUID, entity_id: uuid.UUID
) -> M | None:
    """Primary-key lookup that also checks the tenant. Use it wherever the id does not come
    through a composite tenant foreign key (e.g. polymorphic ``entity_id`` columns)."""
    m = cast(Any, model)
    stmt = select(model).where(m.organization_id == organization_id, m.id == entity_id)
    return session.scalars(stmt).one_or_none()
