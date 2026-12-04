"""In-app notifications and email via an outbox job (no sending inside a transaction)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.notifications.models import Communication, Notification
from app.modules.users.models import User
from app.workers import queue

EMAIL_JOB = "notification.email"
SEND_JOB = "communication.send"


class EmailSendError(Exception):
    def __init__(self, safe_message: str, *, retryable: bool) -> None:
        super().__init__(safe_message)
        self.safe_message, self.retryable = safe_message, retryable


class EmailProvider(Protocol):
    name: str

    def send(self, to: str, subject: str, body: str) -> str:
        """Send and return the provider message id."""
        ...


class MockEmailProvider:
    """Records the message locally; nothing leaves the machine (EMAIL_PROVIDER=mock)."""

    name = "mock"

    def send(self, to: str, subject: str, body: str) -> str:
        return f"mock-{uuid.uuid4().hex[:16]}"


def get_email_provider() -> EmailProvider:
    return MockEmailProvider()


def notify(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_ids: Iterable[uuid.UUID],
    kind: str,
    title: str,
    body: str,
    dedupe_key: str,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    link: str | None = None,
    email: bool = True,
) -> list[Notification]:
    """Create one notification per user unless (user, dedupe_key) already exists."""
    created: list[Notification] = []
    for user_id in dict.fromkeys(user_ids):
        exists = db.scalar(
            select(Notification.id).where(
                Notification.organization_id == organization_id,
                Notification.user_id == user_id,
                Notification.dedupe_key == dedupe_key,
            )
        )
        if exists:
            continue
        n = Notification(
            organization_id=organization_id,
            user_id=user_id,
            kind=kind,
            title=title[:300],
            body=body,
            entity_type=entity_type,
            entity_id=entity_id,
            link=link,
            dedupe_key=dedupe_key,
        )
        db.add(n)
        db.flush()
        if email:
            queue.enqueue(
                db,
                organization_id=organization_id,
                job_type=EMAIL_JOB,
                idempotency_key=f"email:{n.id}",
                payload={"notification_id": str(n.id)},
                max_attempts=5,
            )
        created.append(n)
    return created


def send_email_for(
    db: Session, organization_id: uuid.UUID, notification_id: uuid.UUID, provider: EmailProvider
) -> Communication:
    """Send one notification email; idempotent (a sent communication is reused)."""
    n = db.scalars(
        select(Notification).where(
            Notification.organization_id == organization_id, Notification.id == notification_id
        )
    ).one()
    existing = db.scalars(
        select(Communication).where(
            Communication.organization_id == organization_id,
            Communication.notification_id == n.id,
            Communication.status == "sent",
        )
    ).one_or_none()
    if existing is not None:
        return existing
    user = db.get_one(User, n.user_id)
    # Only the title, a short body and a link: no amounts beyond what the title says,
    # no document contents (CLAUDE.md §4.10 minimal content).
    body = f"{n.body}\n\nOpen in the app: {n.link or '/'}"
    message_id = provider.send(user.email, n.title, body)
    comm = Communication(
        organization_id=organization_id,
        channel="email",
        direction="outbound",
        related_entity_type=n.entity_type,
        related_entity_id=n.entity_id,
        notification_id=n.id,
        recipient=user.email,
        subject=n.title,
        body_redacted_or_safe=body,
        provider=provider.name,
        provider_message_id=message_id,
        status="sent",
        sent_at=datetime.now(UTC),
    )
    db.add(comm)
    db.flush()
    return comm


def queue_email(
    db: Session,
    *,
    organization_id: uuid.UUID,
    recipient: str,
    subject: str,
    body: str,
    related_entity_type: str | None,
    related_entity_id: uuid.UUID | None,
) -> Communication:
    """Record an outbound email as queued and enqueue its sending (outbox pattern)."""
    if any(c in subject or c in recipient for c in "\r\n\x00"):
        # Header injection guard (INV-22): callers validate; this is defence in depth.
        raise ValueError("Email subject and recipient must be a single line")
    comm = Communication(
        organization_id=organization_id,
        channel="email",
        direction="outbound",
        related_entity_type=related_entity_type,
        related_entity_id=related_entity_id,
        recipient=recipient,
        subject=subject[:300],
        body_redacted_or_safe=body,
        provider=get_email_provider().name,
        status="queued",
    )
    db.add(comm)
    db.flush()
    queue.enqueue(
        db,
        organization_id=organization_id,
        job_type=SEND_JOB,
        idempotency_key=f"comm:{comm.id}",
        payload={"communication_id": str(comm.id)},
        max_attempts=5,
    )
    return comm


def send_queued(
    db: Session, organization_id: uuid.UUID, communication_id: uuid.UUID, provider: EmailProvider
) -> Communication:
    comm = db.scalars(
        select(Communication)
        .where(
            Communication.organization_id == organization_id, Communication.id == communication_id
        )
        .with_for_update()
    ).one()
    if comm.status == "sent":
        return comm  # idempotent on retry
    comm.provider_message_id = provider.send(
        comm.recipient, comm.subject, comm.body_redacted_or_safe
    )
    comm.provider, comm.status, comm.sent_at = provider.name, "sent", datetime.now(UTC)
    db.flush()
    return comm
