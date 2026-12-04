from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import StringConstraints
from sqlalchemy import Select, case, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.money import AmountField
from app.core.pagination import InvalidSortError, Page, PageParams, page_params, paginate
from app.core.permissions import Permission
from app.core.schemas import RequestModel, ResponseModel
from app.core.tenancy import OrgContext
from app.modules.auth.dependencies import require
from app.modules.exceptions import service
from app.modules.exceptions.models import (
    OPEN_STATUSES,
    ExceptionSeverity,
    ExceptionStatus,
    WorkException,
)
from app.modules.invoices import service as invoices
from app.modules.invoices.models import Invoice
from app.modules.users.models import User
from app.modules.vendors.models import Vendor

router = APIRouter(prefix="/exceptions", tags=["exceptions"])
DbSession = Annotated[Session, Depends(get_db)]
CanRead = Annotated[OrgContext, Depends(require(Permission.EXCEPTIONS_READ))]
CanResolve = Annotated[OrgContext, Depends(require(Permission.EXCEPTIONS_RESOLVE))]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]


class AssignIn(RequestModel):
    user_id: uuid.UUID | None


class NoteIn(RequestModel):
    note: Note


class ResolveIn(RequestModel):
    resolution_code: str
    notes: Note


class ExceptionOut(ResponseModel):
    id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    entity_label: str | None
    exception_type: str
    severity: ExceptionSeverity
    status: ExceptionStatus
    blocking: bool
    title: str
    description: str
    recommended_action: str | None
    evidence_json: dict[str, Any]
    project_id: uuid.UUID | None
    vendor_id: uuid.UUID | None
    vendor_name: str | None
    amount_at_risk: AmountField | None
    assigned_to_user_id: uuid.UUID | None
    assigned_to_name: str | None
    due_at: datetime | None
    overdue: bool
    resolution_code: str | None
    resolution_notes: str | None
    resolved_at: datetime | None
    created_at: datetime
    allowed_resolutions: list[str]
    # False for internal problems (e.g. cancelled PO, missing receiving record) that a
    # supplier cannot fix; the UI should not offer "Contact supplier" then (INV-22).
    supplier_contact_allowed: bool


def _allowed(exc: WorkException, ctx: OrgContext) -> list[str]:
    if exc.status not in OPEN_STATUSES:
        return []
    codes = [
        c
        for c, types in service.OPERATIONAL_CODES.items()
        if types is None or exc.exception_type in types
    ]
    if ctx.can(Permission.EXCEPTIONS_ACCEPT_FINANCIAL):
        codes += [c for c, types in service.FINANCIAL_CODES.items() if exc.exception_type in types]
    return codes


def present(db: Session, ctx: OrgContext, items: list[WorkException]) -> list[ExceptionOut]:
    if not items:
        return []
    users = {
        u.id: u.full_name
        for u in db.scalars(
            select(User).where(
                User.id.in_({e.assigned_to_user_id for e in items if e.assigned_to_user_id})
            )
        )
    }
    vendors = {
        v.id: v.display_name
        for v in db.scalars(
            select(Vendor).where(Vendor.id.in_({e.vendor_id for e in items if e.vendor_id}))
        )
    }
    labels = {
        i.id: f"Invoice {i.invoice_number}"
        for i in db.scalars(
            select(Invoice).where(
                Invoice.id.in_({e.entity_id for e in items if e.entity_type == "invoice"})
            )
        )
    }
    now = datetime.now(UTC)
    return [
        ExceptionOut(
            **{
                c: getattr(e, c)
                for c in (
                    "id",
                    "entity_type",
                    "entity_id",
                    "exception_type",
                    "severity",
                    "status",
                    "blocking",
                    "title",
                    "description",
                    "recommended_action",
                    "evidence_json",
                    "project_id",
                    "vendor_id",
                    "amount_at_risk",
                    "assigned_to_user_id",
                    "due_at",
                    "resolution_code",
                    "resolution_notes",
                    "resolved_at",
                    "created_at",
                )
            },
            entity_label=labels.get(e.entity_id),
            vendor_name=vendors.get(e.vendor_id) if e.vendor_id else None,
            assigned_to_name=users.get(e.assigned_to_user_id) if e.assigned_to_user_id else None,
            overdue=bool(e.due_at and e.status in OPEN_STATUSES and e.due_at < now),
            allowed_resolutions=_allowed(e, ctx),
            supplier_contact_allowed=service.supplier_contact_allowed(e),
        )
        for e in items
    ]


# Severity is stored as text; sort it by rank, not alphabetically (INV-10).
_SEVERITY_RANK = case(
    {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4},
    value=WorkException.severity,
    else_=-1,
)
_SORTS: dict[str, Any] = {
    "created_at": WorkException.created_at,
    "due_at": WorkException.due_at,
    "amount_at_risk": WorkException.amount_at_risk,
    "severity": _SEVERITY_RANK,
}


def _sorted(stmt: Select[Any], sort: str | None) -> Select[Any]:
    """Allowlisted sort with empty values always last (e.g. "largest amount first")."""
    default = (WorkException.created_at.desc(), WorkException.id)
    if not sort:
        return stmt.order_by(*default)
    key = sort.lstrip("-")
    column = _SORTS.get(key)
    if column is None:
        raise InvalidSortError(
            f"Unsupported sort field '{key}'", details={"allowed": sorted(_SORTS)}
        )
    ordered = column.desc() if sort.startswith("-") else column.asc()
    return stmt.order_by(ordered.nulls_last(), *default)


@router.get("", response_model=Page[ExceptionOut])
def list_exceptions(
    ctx: CanRead,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    state: Literal["open", "closed", "all"] = "open",
    exception_type: Annotated[str | None, Query(max_length=60)] = None,
    severity: ExceptionSeverity | None = None,
    assigned_to: Literal["me", "unassigned"] | None = None,
    vendor_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    entity_id: uuid.UUID | None = None,
    min_amount: Annotated[Decimal | None, Query(ge=0)] = None,
    older_than_days: Annotated[int | None, Query(ge=0, le=3650)] = None,
) -> Page[ExceptionOut]:
    stmt = select(WorkException).where(WorkException.organization_id == ctx.organization_id)
    if ctx.is_project_scoped:
        stmt = stmt.where(WorkException.project_id.in_(ctx.project_ids))
    if state == "open":
        stmt = stmt.where(WorkException.status.in_(OPEN_STATUSES))
    elif state == "closed":
        stmt = stmt.where(WorkException.status.notin_(OPEN_STATUSES))
    if exception_type:
        stmt = stmt.where(WorkException.exception_type == exception_type)
    if severity:
        stmt = stmt.where(WorkException.severity == severity)
    if assigned_to == "me":
        stmt = stmt.where(WorkException.assigned_to_user_id == ctx.user_id)
    elif assigned_to == "unassigned":
        stmt = stmt.where(WorkException.assigned_to_user_id.is_(None))
    if vendor_id:
        stmt = stmt.where(WorkException.vendor_id == vendor_id)
    if project_id:
        stmt = stmt.where(WorkException.project_id == project_id)
    if entity_id:
        stmt = stmt.where(WorkException.entity_id == entity_id)
    if min_amount is not None:
        stmt = stmt.where(WorkException.amount_at_risk >= min_amount)
    if older_than_days is not None:
        stmt = stmt.where(
            WorkException.created_at <= datetime.now(UTC) - timedelta(days=older_than_days)
        )
    stmt = _sorted(stmt, params.sort)
    items, total = paginate(db, stmt, params)
    return Page(
        items=present(db, ctx, items), total=total, limit=params.limit, offset=params.offset
    )


class AssigneeOut(ResponseModel):
    user_id: uuid.UUID
    full_name: str
    role: str


@router.get("/assignees", response_model=list[AssigneeOut])
def list_assignees(ctx: CanResolve, db: DbSession) -> list[AssigneeOut]:
    return [
        AssigneeOut(user_id=uid, full_name=name, role=role.value)
        for uid, name, role in service.assignees(db, ctx)
    ]


@router.get("/{exception_id}", response_model=ExceptionOut)
def get_exception(exception_id: uuid.UUID, ctx: CanRead, db: DbSession) -> ExceptionOut:
    return present(db, ctx, [service.load(db, ctx, exception_id)])[0]


@router.post("/{exception_id}/assign", response_model=ExceptionOut)
def assign(exception_id: uuid.UUID, body: AssignIn, ctx: CanResolve, db: DbSession) -> ExceptionOut:
    exc = service.load(db, ctx, exception_id, for_update=True)
    service.assign(db, ctx, exc, body.user_id)
    db.commit()
    return present(db, ctx, [exc])[0]


@router.post("/{exception_id}/waiting", response_model=ExceptionOut)
def waiting(exception_id: uuid.UUID, body: NoteIn, ctx: CanResolve, db: DbSession) -> ExceptionOut:
    exc = service.load(db, ctx, exception_id, for_update=True)
    service.set_waiting(db, ctx, exc, body.note)
    db.commit()
    return present(db, ctx, [exc])[0]


@router.post("/{exception_id}/resolve", response_model=ExceptionOut)
def resolve(
    exception_id: uuid.UUID, body: ResolveIn, ctx: CanResolve, db: DbSession
) -> ExceptionOut:
    exc = service.load(db, ctx, exception_id, for_update=True)
    result = service.resolve(db, ctx, exc, body.resolution_code, body.notes)
    invoices.after_exception_resolved(db, ctx, result, exc.evidence_json, body.notes)
    db.commit()
    return present(db, ctx, [exc])[0]


# --- Assignees and supplier clarification (completion pass) -------------------------------------


class SupplierMessage(RequestModel):
    recipient: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
        ),
    ]
    # Single line only: CR/LF in a subject is an email header-injection attempt (INV-22).
    subject: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=3, max_length=300, pattern=r"^[^\r\n\x00]+$"
        ),
    ]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=5000)]


class SupplierDraftOut(ResponseModel):
    recipient: str | None
    subject: str
    body: str
    note: str


class CommunicationOut(ResponseModel):
    id: uuid.UUID
    recipient: str
    subject: str
    status: str
    provider: str
    sent_at: datetime | None
    created_at: datetime


@router.get("/{exception_id}/supplier-message", response_model=SupplierDraftOut)
def supplier_message_draft(
    exception_id: uuid.UUID, ctx: CanResolve, db: DbSession
) -> SupplierDraftOut:
    exc = service.load(db, ctx, exception_id)
    service.ensure_supplier_contact_allowed(exc)
    d = service.supplier_draft(db, exc)
    return SupplierDraftOut(
        recipient=d.recipient,
        subject=d.subject,
        body=d.body,
        note="Drafted from a template (no AI). Review and edit before sending.",
    )


@router.post("/{exception_id}/contact-supplier", response_model=ExceptionOut)
def contact_supplier(
    exception_id: uuid.UUID, body: SupplierMessage, ctx: CanResolve, db: DbSession
) -> ExceptionOut:
    exc = service.load(db, ctx, exception_id, for_update=True)
    service.ensure_supplier_contact_allowed(exc)
    service.contact_supplier(db, ctx, exc, body.recipient, body.subject, body.body)
    db.commit()
    return present(db, ctx, [exc])[0]


@router.get("/{exception_id}/communications", response_model=list[CommunicationOut])
def exception_communications(
    exception_id: uuid.UUID, ctx: CanRead, db: DbSession
) -> list[CommunicationOut]:
    from app.modules.notifications.models import Communication

    exc = service.load(db, ctx, exception_id)
    rows = db.scalars(
        select(Communication)
        .where(
            Communication.organization_id == exc.organization_id,
            Communication.related_entity_id == exc.id,
        )
        .order_by(Communication.created_at)
    )
    return [
        CommunicationOut(
            id=c.id,
            recipient=c.recipient,
            subject=c.subject,
            status=c.status,
            provider=c.provider,
            sent_at=c.sent_at,
            created_at=c.created_at,
        )
        for c in rows
    ]
