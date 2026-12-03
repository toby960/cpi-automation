"""Small helpers shared by CRUD services."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError


def escape_like(term: str) -> str:
    """Escape LIKE wildcards so user search text is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def check_version(current: int, expected: int) -> None:
    if current != expected:
        raise ConflictError(
            "This record was changed by someone else. Reload and try again.",
            details={"current_version": current},
        )


def apply_changes(obj: Any, changes: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Set attributes and return (before, after) for the fields that actually changed."""
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for key, value in changes.items():
        old = getattr(obj, key)
        if old != value:
            before[key], after[key] = old, value
            setattr(obj, key, value)
    if after and hasattr(obj, "version"):
        obj.version += 1
    return before, after


def flush_or_conflict(db: Session, message: str) -> None:
    """Flush, translating a unique-constraint race into a 409 instead of a 500."""
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) == "23505":  # unique_violation
            raise ConflictError(message) from exc
        raise
