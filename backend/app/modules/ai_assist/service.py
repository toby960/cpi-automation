"""Suggestion lifecycle and the single, guarded way to call a model (plan §3).

A suggestion is proposed (stored with its evidence and provenance), then a person
accepts or rejects it; each step is audited. Accepting never bypasses the normal
service: the feature module applies the change through the same audited use case a
person would use by hand. If the record changed after the suggestion was made, the
suggestion expires instead of being applied to different data.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.providers.base import ProviderError, TaskRequest
from app.ai.providers.factory import get_llm_provider
from app.ai.tasks import TASKS
from app.core.errors import ConflictError, NotFoundError
from app.core.money import to_json_safe
from app.core.tenancy import OrgContext
from app.modules.ai_assist import features
from app.modules.ai_assist.models import AISuggestion, SuggestionSource, SuggestionStatus
from app.modules.audit.service import record_audit

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CallSite:
    """Who asks, for which feature and record: every model call is attributed."""

    ctx: OrgContext
    feature: str
    entity_type: str
    entity_id: uuid.UUID


@dataclass
class ModelAnswer:
    output: BaseModel | None
    provider: str
    model: str | None
    prompt_version: str
    usage: dict[str, Any]
    note: str | None = None  # why there is no output (cap, provider error, invalid)
    called: bool = False


def call_model(db: Session, site: CallSite, task: str, data: dict[str, Any]) -> ModelAnswer:
    """Run one structured task, within the shared daily cap, and schema-validate it.

    Never raises for provider problems: AI is optional, so callers fall back to the
    deterministic result and show the note. The open transaction is committed first,
    so no database transaction is held while a provider is called (CLAUDE.md §10.1);
    callers therefore re-read anything they need to lock afterwards. A call that yields
    no usable output is still recorded (``discarded``) so it counts toward the cap."""
    spec = TASKS[task]
    provider = get_llm_provider()
    org_id = site.ctx.organization_id
    if features.cap_reached(db, org_id, provider.name):
        return ModelAnswer(
            None,
            provider.name,
            None,
            spec.prompt_version,
            {},
            note="Daily AI limit reached; showing rule-based results only",
        )
    db.commit()
    try:
        result = provider.run_task(TaskRequest(task, data))
    except ProviderError as exc:
        logger.warning("ai_task_failed", extra={"task": task, "provider": provider.name})
        answer = ModelAnswer(
            None, provider.name, None, spec.prompt_version, {}, note=exc.safe_message, called=True
        )
        discard(db, site, answer, "provider_error")
        return answer
    try:
        output = spec.output.model_validate(result.raw)
    except ValidationError:
        logger.warning("ai_task_invalid_output", extra={"task": task, "provider": provider.name})
        answer = ModelAnswer(
            None,
            result.provider,
            result.model,
            spec.prompt_version,
            result.usage,
            note="The AI answer did not pass validation and was discarded",
            called=True,
        )
        discard(db, site, answer, "invalid_output")
        return answer
    return ModelAnswer(
        output, result.provider, result.model, spec.prompt_version, result.usage, called=True
    )


def discard(
    db: Session, site: CallSite, answer: ModelAnswer, why: str, detail: dict[str, Any] | None = None
) -> AISuggestion:
    """Record a model call whose answer is not shown to anyone."""
    s = AISuggestion(
        organization_id=site.ctx.organization_id,
        feature=site.feature,
        entity_type=site.entity_type,
        entity_id=site.entity_id,
        target_key="discarded",
        source=SuggestionSource.AI,
        provider=answer.provider,
        model=answer.model,
        prompt_version=answer.prompt_version,
        output_json=to_json_safe({"discarded": why, **(detail or {})}),
        status=SuggestionStatus.DISCARDED,
        created_by_user_id=site.ctx.user_id,
        prompt_tokens=int(answer.usage.get("prompt_tokens", 0) or 0),
        completion_tokens=int(answer.usage.get("completion_tokens", 0) or 0),
    )
    db.add(s)
    db.flush()
    return s


def propose(
    db: Session,
    ctx: OrgContext,
    *,
    feature: str,
    entity_type: str,
    entity_id: uuid.UUID,
    target_key: str,
    source: SuggestionSource,
    output: dict[str, Any],
    input_refs: dict[str, Any] | None = None,
    entity_version: int | None = None,
    answer: ModelAnswer | None = None,
) -> AISuggestion:
    """Store a suggestion; an older open one for the same target is expired."""
    for old in open_for(db, ctx.organization_id, entity_type, entity_id, feature, target_key):
        old.status = SuggestionStatus.EXPIRED
    usage = answer.usage if answer else {}
    s = AISuggestion(
        organization_id=ctx.organization_id,
        feature=feature,
        entity_type=entity_type,
        entity_id=entity_id,
        target_key=target_key,
        entity_version=entity_version,
        source=source,
        provider=answer.provider if answer and source is SuggestionSource.AI else None,
        model=answer.model if answer and source is SuggestionSource.AI else None,
        prompt_version=answer.prompt_version if answer and source is SuggestionSource.AI else None,
        input_refs_json=to_json_safe(input_refs or {}),
        output_json=to_json_safe(output),
        status=SuggestionStatus.PROPOSED,
        created_by_user_id=ctx.user_id,
        prompt_tokens=int(usage.get("prompt_tokens", 0) or 0),
        completion_tokens=int(usage.get("completion_tokens", 0) or 0),
    )
    db.add(s)
    db.flush()
    record_audit(
        db,
        ctx=ctx,
        action="ai.suggestion_proposed",
        entity_type=entity_type,
        entity_id=entity_id,
        after={
            "suggestion_id": s.id,
            "feature": feature,
            "target": target_key,
            "source": source,
            "provider": s.provider,
            "prompt_version": s.prompt_version,
        },
    )
    return s


def record_call(
    db: Session,
    ctx: OrgContext,
    *,
    feature: str,
    entity_type: str,
    entity_id: uuid.UUID,
    answer: ModelAnswer,
    output: dict[str, Any],
    target_key: str | None = None,
) -> AISuggestion:
    """Advice that needs no accept step (a summary, questions, an answer): stored with
    its provenance for cost and quality reporting; a person may dismiss it."""
    s = propose(
        db,
        ctx,
        feature=feature,
        entity_type=entity_type,
        entity_id=entity_id,
        target_key=target_key or feature,
        source=SuggestionSource.AI,
        output=output,
        answer=answer,
    )
    return s


def open_for(
    db: Session,
    organization_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    feature: str | None = None,
    target_key: str | None = None,
) -> list[AISuggestion]:
    stmt = select(AISuggestion).where(
        AISuggestion.organization_id == organization_id,
        AISuggestion.entity_type == entity_type,
        AISuggestion.entity_id == entity_id,
        AISuggestion.status == SuggestionStatus.PROPOSED,
    )
    if feature:
        stmt = stmt.where(AISuggestion.feature == feature)
    if target_key:
        stmt = stmt.where(AISuggestion.target_key == target_key)
    return list(db.scalars(stmt.order_by(AISuggestion.created_at)))


def load(
    db: Session, ctx: OrgContext, suggestion_id: uuid.UUID, *, for_update: bool = False
) -> AISuggestion:
    stmt = select(AISuggestion).where(
        AISuggestion.organization_id == ctx.organization_id, AISuggestion.id == suggestion_id
    )
    if for_update:
        stmt = stmt.with_for_update()
    s = db.scalars(stmt).one_or_none()
    if s is None:
        raise NotFoundError("Suggestion not found")
    return s


def ensure_open(s: AISuggestion) -> None:
    if s.status is not SuggestionStatus.PROPOSED:
        raise ConflictError(f"This suggestion is already {s.status.value}")


def expire(db: Session, ctx: OrgContext, s: AISuggestion, why: str) -> None:
    s.status = SuggestionStatus.EXPIRED
    s.decided_at, s.decided_by_user_id = datetime.now(UTC), ctx.user_id
    record_audit(
        db,
        ctx=ctx,
        action="ai.suggestion_expired",
        entity_type=s.entity_type,
        entity_id=s.entity_id,
        after={"suggestion_id": s.id, "feature": s.feature},
        reason=why,
    )


def decide(
    db: Session,
    ctx: OrgContext,
    s: AISuggestion,
    *,
    accepted: bool,
    detail: dict[str, Any] | None = None,
    reason: str | None = None,
) -> None:
    ensure_open(s)
    s.status = SuggestionStatus.ACCEPTED if accepted else SuggestionStatus.REJECTED
    s.decided_at, s.decided_by_user_id = datetime.now(UTC), ctx.user_id
    record_audit(
        db,
        ctx=ctx,
        action="ai.suggestion_accepted" if accepted else "ai.suggestion_rejected",
        entity_type=s.entity_type,
        entity_id=s.entity_id,
        after={"suggestion_id": s.id, "feature": s.feature, "source": s.source, **(detail or {})},
        reason=reason,
    )
