"""Shared Pydantic building blocks for request/response schemas."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.errors import AppError

Code = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._\-/ ]*$",
    ),
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]


class RequestModel(BaseModel):
    """Rejects unknown fields so typos and mass-assignment attempts fail loudly."""

    model_config = ConfigDict(extra="forbid")


class ResponseModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PatchModel(RequestModel):
    """Partial update. ``version`` is required for optimistic concurrency."""

    version: int

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True, exclude={"version"})


class FieldRequiredError(AppError):
    status_code = 422
    code = "validation_error"


def reject_nulls(changes: dict[str, Any], fields: Iterable[str]) -> None:
    nulls = [f for f in fields if f in changes and changes[f] is None]
    if nulls:
        raise FieldRequiredError(
            "Required fields cannot be cleared",
            details=[{"loc": ["body", f], "msg": "Field cannot be null"} for f in nulls],
        )
