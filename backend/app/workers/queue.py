"""Postgres job queue (D-07): enqueue inside business transactions; claim with
FOR UPDATE SKIP LOCKED so several workers never take the same job."""

from __future__ import annotations

import random
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.workers.models import Job, JobStatus

STALE_LOCK_AFTER = timedelta(minutes=15)
BACKOFF_BASE_SECONDS = 15
BACKOFF_CAP_SECONDS = 15 * 60


def now() -> datetime:
    return datetime.now(UTC)


def enqueue(
    db: Session,
    *,
    organization_id: uuid.UUID,
    job_type: str,
    idempotency_key: str,
    payload: dict[str, Any],
    max_attempts: int = 4,
) -> Job:
    """Insert a job in the caller's transaction (outbox). Same key -> same job."""
    existing = db.scalars(
        select(Job).where(
            Job.organization_id == organization_id,
            Job.job_type == job_type,
            Job.idempotency_key == idempotency_key,
        )
    ).one_or_none()
    if existing is not None:
        return existing
    job = Job(
        organization_id=organization_id,
        job_type=job_type,
        idempotency_key=idempotency_key,
        payload_json=payload,
        max_attempts=max_attempts,
        status=JobStatus.QUEUED,
    )
    db.add(job)
    db.flush()
    return job


def claim_next(db: Session, worker_id: str) -> Job | None:
    """Claim one runnable job (queued and due, or running with a stale lock)."""
    current = now()
    job = db.scalars(
        select(Job)
        .where(
            or_(
                (Job.status == JobStatus.QUEUED) & (Job.run_after <= current),
                (Job.status == JobStatus.RUNNING) & (Job.locked_at < current - STALE_LOCK_AFTER),
            )
        )
        .order_by(Job.run_after, Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).one_or_none()
    if job is None:
        return None
    job.status = JobStatus.RUNNING
    job.locked_at = current
    job.locked_by = worker_id
    job.attempts += 1
    return job


def backoff_delay(attempt: int) -> timedelta:
    """Exponential backoff with full jitter."""
    ceiling = min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2 ** max(0, attempt - 1))
    return timedelta(seconds=random.uniform(ceiling / 2, ceiling))  # noqa: S311 (not crypto)


def mark_succeeded(job: Job) -> None:
    job.status = JobStatus.SUCCEEDED
    job.completed_at = now()
    job.locked_at = None
    job.last_error_safe = None


def mark_retry_or_failed(job: Job, safe_error: str, *, retryable: bool) -> bool:
    """Returns True if the job will be retried."""
    job.last_error_safe = safe_error[:500]
    job.locked_at = None
    if retryable and job.attempts < job.max_attempts:
        job.status = JobStatus.QUEUED
        job.run_after = now() + backoff_delay(job.attempts)
        return True
    job.status = JobStatus.FAILED
    job.completed_at = now()
    return False
