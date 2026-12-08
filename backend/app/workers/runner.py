"""Background worker: ``python -m app.workers.runner`` (or ``make worker``)."""

from __future__ import annotations

import logging
import os
import signal
import socket
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session

from app import models  # noqa: F401  (register all ORM models)
from app.ai.extraction import pipeline
from app.ai.providers.base import LLMProvider
from app.ai.providers.factory import get_llm_provider
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import configure_logging, organization_id_var
from app.modules.accounting import service as accounting
from app.modules.accounting.models import IntegrationConnection, IntegrationSyncEvent
from app.modules.accounting.providers import AccountingProvider, get_accounting_provider
from app.modules.approvals import reminders
from app.modules.notifications import service as notifications
from app.storage.provider import ObjectStorageProvider, get_storage
from app.workers import queue
from app.workers.models import Job

logger = logging.getLogger("app.worker")

SWEEP_EVERY_SECONDS = 15 * 60
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"


@contextmanager
def default_session_scope() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def run_once(
    session_scope: pipeline.SessionScope = default_session_scope,
    storage: ObjectStorageProvider | None = None,
    provider: LLMProvider | None = None,
    accounting_provider: AccountingProvider | None = None,
) -> Job | None:
    """Claim and run at most one job. Returns the job (with its final state) or None."""
    with session_scope() as db:
        job = queue.claim_next(db, WORKER_ID)
        db.commit()
    if job is None:
        return None

    organization_id_var.set(str(job.organization_id))
    started = time.perf_counter()
    try:
        if job.job_type == pipeline.JOB_TYPE:
            pipeline.run_extraction(
                job, session_scope, storage or get_storage(), provider or get_llm_provider()
            )
        elif job.job_type == notifications.EMAIL_JOB:
            _send_email(job, session_scope)
        elif job.job_type == accounting.EXPORT_JOB:
            _export_bill(job, session_scope, accounting_provider)
        elif job.job_type == notifications.SEND_JOB:
            with session_scope() as db:
                notifications.send_queued(
                    db,
                    job.organization_id,
                    uuid.UUID(str(job.payload_json["communication_id"])),
                    notifications.get_email_provider(),
                )
                db.commit()
        else:
            raise pipeline.JobError(f"Unknown job type {job.job_type}", retryable=False)
    except pipeline.JobError as exc:
        _finish_failed(job, session_scope, exc)
    except Exception:  # unexpected: log internally, store only a safe message
        logger.exception("job_crashed", extra={"job_id": str(job.id), "job_type": job.job_type})
        _finish_failed(
            job, session_scope, pipeline.JobError("Unexpected processing error", retryable=True)
        )
    else:
        with session_scope() as db:
            fresh = db.get_one(Job, job.id)
            queue.mark_succeeded(fresh)
            db.commit()
            job = fresh
    logger.info(
        "job_finished",
        extra={
            "job_id": str(job.id),
            "job_type": job.job_type,
            "status": job.status,
            "attempts": job.attempts,
            "duration_ms": round((time.perf_counter() - started) * 1000),
        },
    )
    return job


def _send_email(job: Job, session_scope: pipeline.SessionScope) -> None:
    with session_scope() as db:
        notifications.send_email_for(
            db,
            job.organization_id,
            uuid.UUID(str(job.payload_json["notification_id"])),
            notifications.get_email_provider(),
        )
        db.commit()


def _export_bill(
    job: Job, session_scope: pipeline.SessionScope, provider: AccountingProvider | None
) -> None:
    event_id = uuid.UUID(str(job.payload_json["sync_event_id"]))
    if provider is None:
        with session_scope() as db:
            event = db.get_one(IntegrationSyncEvent, event_id)
            name = db.get_one(IntegrationConnection, event.connection_id).provider
        provider = get_accounting_provider(name, session_scope)
    outcome = accounting.run_export(session_scope, job.organization_id, event_id, provider)
    if outcome.safe_error is not None:
        raise pipeline.JobError(outcome.safe_error, retryable=outcome.retryable)


def _finish_failed(
    job: Job, session_scope: pipeline.SessionScope, error: pipeline.JobError
) -> None:
    with session_scope() as db:
        fresh = db.get_one(Job, job.id)
        will_retry = queue.mark_retry_or_failed(
            fresh, error.safe_message, retryable=error.retryable
        )
        db.commit()
        job.status, job.attempts, job.last_error_safe = (
            fresh.status,
            fresh.attempts,
            fresh.last_error_safe,
        )
    if job.job_type == pipeline.JOB_TYPE:
        pipeline.on_extraction_failure(job, session_scope, error, will_retry)


_stop_requested = False


def _request_stop(signum: int, _frame: object) -> None:
    """SIGTERM/SIGINT (a container stop or redeploy): finish the current job, then exit."""
    global _stop_requested
    _stop_requested = True
    logger.info("worker_stopping", extra={"worker_id": WORKER_ID, "signal": signum})


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)
    logger.info(
        "worker_started", extra={"worker_id": WORKER_ID, "llm_provider": settings.llm_provider}
    )
    last_sweep = 0.0
    while not _stop_requested:
        if time.monotonic() - last_sweep > SWEEP_EVERY_SECONDS:
            last_sweep = time.monotonic()
            try:
                with default_session_scope() as db:
                    result = reminders.sweep(db)
                    db.commit()
                logger.info("approval_sweep", extra=result)
            except Exception:
                logger.exception("approval_sweep_failed")
        try:
            job = run_once()
        except Exception:
            logger.exception("worker_loop_error")
            job = None
        if job is None and not _stop_requested:
            time.sleep(settings.worker_poll_seconds)
    logger.info("worker_stopped", extra={"worker_id": WORKER_ID})


if __name__ == "__main__":
    main()
