"""Liveness and readiness endpoints. They expose no configuration or version details."""

from __future__ import annotations

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


class HealthStatus(BaseModel):
    status: Literal["ok"]


@router.get("", response_model=HealthStatus, summary="Liveness check")
def liveness() -> HealthStatus:
    return HealthStatus(status="ok")


@router.get("/ready", response_model=HealthStatus, summary="Readiness check (database)")
def readiness(db: Annotated[Session, Depends(get_db)]) -> HealthStatus:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.warning("readiness_db_unavailable", extra={"error_type": type(exc).__name__})
        raise ServiceUnavailableError("Database is unavailable") from exc
    return HealthStatus(status="ok")
