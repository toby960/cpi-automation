"""Concurrency of the Postgres job queue, using real separate connections."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import Engine, delete
from sqlalchemy.orm import Session

from app.modules.organizations.models import Organization
from app.workers import queue
from app.workers.models import Job, JobStatus

pytestmark = pytest.mark.db


def test_two_workers_never_claim_the_same_job(engine: Engine) -> None:
    org_id = uuid.uuid4()
    with Session(engine) as setup:  # committed data, cleaned up below (no audit rows)
        setup.add(Organization(id=org_id, name=f"Queue test {org_id}"))
        setup.flush()
        for i in range(2):
            queue.enqueue(
                setup,
                organization_id=org_id,
                job_type="test.noop",
                idempotency_key=f"k{i}",
                payload={},
            )
        setup.commit()
    try:
        with Session(engine) as w1, Session(engine) as w2:
            first = queue.claim_next(w1, "w1")  # w1 holds its row lock (uncommitted)
            second = queue.claim_next(w2, "w2")  # must skip the locked row
            third = queue.claim_next(w2, "w2")
            assert first is not None and second is not None
            assert first.id != second.id
            assert third is None or third.id not in (first.id, second.id)
            assert first.status == JobStatus.RUNNING and first.attempts == 1
            w1.rollback()
            w2.rollback()
    finally:
        with Session(engine) as cleanup:
            cleanup.execute(delete(Job).where(Job.organization_id == org_id))
            cleanup.execute(delete(Organization).where(Organization.id == org_id))
            cleanup.commit()


def test_enqueue_is_idempotent(db: Session) -> None:
    org = Organization(name="Idem")
    db.add(org)
    db.flush()
    a = queue.enqueue(db, organization_id=org.id, job_type="t", idempotency_key="same", payload={})
    b = queue.enqueue(db, organization_id=org.id, job_type="t", idempotency_key="same", payload={})
    assert a.id == b.id


def test_backoff_grows_and_is_capped() -> None:
    d1, d5, d20 = (queue.backoff_delay(n).total_seconds() for n in (1, 5, 20))
    assert 7 <= d1 <= 15
    assert d5 > d1
    assert d20 <= queue.BACKOFF_CAP_SECONDS
