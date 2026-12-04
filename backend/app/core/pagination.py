"""Offset pagination and allowlisted sorting for list endpoints."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Any

from fastapi import Query
from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import AppError

MAX_LIMIT = 200
# Larger offsets are refused (422) instead of overflowing the database integer (QA SEC-09).
MAX_OFFSET = 1_000_000

type SortColumn = ColumnElement[Any] | InstrumentedAttribute[Any]


class InvalidSortError(AppError):
    status_code = 422
    code = "validation_error"


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class PageParams(BaseModel):
    limit: int
    offset: int
    sort: str | None


def page_params(
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
    sort: Annotated[
        str | None, Query(max_length=40, description="Field name; prefix with '-' for descending")
    ] = None,
) -> PageParams:
    return PageParams(limit=limit, offset=offset, sort=sort)


def apply_sort(
    stmt: Select[Any],
    sort: str | None,
    allowed: Mapping[str, SortColumn],
    default: Sequence[SortColumn],
) -> Select[Any]:
    """Apply a client-requested sort only if it is in the allowlist."""
    if not sort:
        return stmt.order_by(*default)
    descending = sort.startswith("-")
    key = sort.lstrip("-")
    column = allowed.get(key)
    if column is None:
        raise InvalidSortError(
            f"Unsupported sort field '{key}'", details={"allowed": sorted(allowed)}
        )
    return stmt.order_by(column.desc() if descending else column.asc(), *default)


def paginate(db: Session, stmt: Select[Any], params: PageParams) -> tuple[list[Any], int]:
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    items = list(db.scalars(stmt.limit(params.limit).offset(params.offset)))
    return items, total
