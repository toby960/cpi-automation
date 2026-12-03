"""Approval reminders and overdue escalation. Idempotent per day: running the
sweep many times sends each reminder once (notification dedupe keys)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.modules.approvals.models import ApprovalRequest, RequestStatus
from app.modules.approvals.service import _label, _link, eligible_users
from app.modules.exceptions import service as exceptions
from app.modules.matching.engine import Finding
from app.modules.notifications import service as notifications
from app.modules.organizations.models import MembershipStatus, OrganizationMembership

ESCALATE_AFTER = timedelta(hours=48)


def sweep(db: Session, now: datetime | None = None) -> dict[str, int]:
    now = now or datetime.now(UTC)
    day = now.date().isoformat()
    counts = {"reminders": 0, "escalations": 0}
    overdue = db.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.status == RequestStatus.PENDING, ApprovalRequest.due_at < now
        )
    )
    for request in overdue:
        step = request.current_step
        if step is None or request.due_at is None:
            continue
        users = eligible_users(db, request, step)
        counts["reminders"] += len(
            notifications.notify(
                db,
                organization_id=request.organization_id,
                user_ids=[u.id for u in users],
                kind="approval_reminder",
                title=f"Reminder: approval overdue for {_label(request)}",
                body=f"Step {step} was due {request.due_at:%Y-%m-%d %H:%M} UTC.",
                dedupe_key=f"reminder:{request.id}:{step}:{day}",
                entity_type=request.entity_type.value,
                entity_id=request.entity_id,
                link=_link(request),
            )
        )
        if now - request.due_at < ESCALATE_AFTER:
            continue
        supervisors = db.scalars(
            select(OrganizationMembership.user_id).where(
                OrganizationMembership.organization_id == request.organization_id,
                OrganizationMembership.status == MembershipStatus.ACTIVE,
                OrganizationMembership.role.in_([Role.OWNER, Role.FINANCE_CONTROLLER]),
            )
        )
        counts["escalations"] += len(
            notifications.notify(
                db,
                organization_id=request.organization_id,
                user_ids=list(supervisors),
                kind="approval_escalation",
                title=f"Escalation: approval stalled for {_label(request)}",
                body=(
                    f"Step {step} has been overdue for more than 48 hours. Consider reassigning it."
                ),
                dedupe_key=f"escalate:{request.id}:{step}:{day}",
                entity_type=request.entity_type.value,
                entity_id=request.entity_id,
                link=_link(request),
            )
        )
        exceptions.sync_findings(
            db,
            organization_id=request.organization_id,
            entity_type="approval_request",
            entity_id=request.id,
            actor_id=None,
            project_id=request.project_id,
            vendor_id=None,
            findings=[
                Finding(
                    "approval_overdue",
                    f"step{step}",
                    "medium",
                    f"Approval overdue: {_label(request)}",
                    f"Step {step} has been waiting more than 48 hours past its due time.",
                    "Remind the approver or reassign the step to another eligible person.",
                    {"step": step},
                    blocking=False,
                )
            ],
        )
    db.flush()
    return counts


def main() -> None:
    from app import models  # noqa: F401
    from app.core.database import get_session_factory

    with get_session_factory()() as db:
        result = sweep(db)
        db.commit()
    print(f"Approval sweep: {result}")


if __name__ == "__main__":
    main()
