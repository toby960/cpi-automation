"""Approval reminders and overdue escalation (APR-14).

* Reminders go out once per 24-hour period counted from the step's due time (not per UTC
  calendar day), so two sweeps either side of midnight never send the same reminder twice.
* Escalation to owners/finance starts once a step is overdue by the policy's own
  ``due_hours`` (default 48 h) and is repeated once per further period.
* Both stop after ``MAX_PERIODS`` periods; the ``approval_overdue`` exception stays open.
* Times in message bodies use the organization's timezone.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.modules.approvals.models import ApprovalPolicy, ApprovalRequest, RequestStatus
from app.modules.approvals.service import _label, _link, eligible_users
from app.modules.exceptions import service as exceptions
from app.modules.matching.engine import Finding
from app.modules.notifications import service as notifications
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
)

ESCALATE_AFTER = timedelta(hours=48)  # fallback when the policy row is missing
PERIOD = timedelta(hours=24)
MAX_PERIODS = 7


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ValueError, KeyError):
        return ZoneInfo("UTC")


def sweep(db: Session, now: datetime | None = None) -> dict[str, int]:
    now = now or datetime.now(UTC)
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
        late = now - request.due_at
        period = int(late / PERIOD)
        if period >= MAX_PERIODS:
            continue
        org = db.get(Organization, request.organization_id)
        tz = _zone(org.timezone if org else None)
        due_local = request.due_at.astimezone(tz)
        label = _label(db, request)
        users = eligible_users(db, request, step)
        counts["reminders"] += len(
            notifications.notify(
                db,
                organization_id=request.organization_id,
                user_ids=[u.id for u in users],
                kind="approval_reminder",
                title=f"Reminder: approval overdue for {label}",
                body=f"Step {step} was due {due_local:%Y-%m-%d %H:%M} ({tz.key}).",
                dedupe_key=f"reminder:{request.id}:{step}:p{period}",
                entity_type=request.entity_type.value,
                entity_id=request.entity_id,
                link=_link(request),
            )
        )
        policy = db.get(ApprovalPolicy, request.policy_id)
        escalate_after = timedelta(hours=policy.due_hours) if policy else ESCALATE_AFTER
        if late < escalate_after:
            continue
        hours = int(escalate_after.total_seconds() // 3600)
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
                title=f"Escalation: approval stalled for {label}",
                body=(
                    f"Step {step} has been overdue for more than {hours} hours. "
                    "Consider reassigning or re-routing it."
                ),
                dedupe_key=f"escalate:{request.id}:{step}:p{period}",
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
                    f"Approval overdue: {label}",
                    f"Step {step} has been waiting more than {hours} hours past its due time.",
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
