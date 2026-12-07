"""AI assistance API (docs/AI_OPPORTUNITIES_PLAN.md).

Every endpoint checks the same permission and record access as the workflow it
assists, and every feature is behind its organization switch. Suggestions are advice:
accepting one runs the normal audited use case as the signed-in user.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import StringConstraints
from sqlalchemy.orm import Session

from app.ai.providers.factory import get_llm_provider
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError, NotFoundError
from app.core.permissions import Permission
from app.core.schemas import RequestModel, ResponseModel
from app.core.tenancy import OrgContext
from app.modules.ai_assist import advice, ask, candidates, features, lines, service
from app.modules.ai_assist.models import AISuggestion
from app.modules.auth.dependencies import require
from app.modules.auth.rate_limit import SlidingWindowLimiter
from app.modules.exceptions import service as exceptions
from app.modules.invoices import service as invoices
from app.modules.organizations.models import Organization
from app.modules.requisitions import service as reqs
from app.modules.sourcing import service as sourcing

router = APIRouter(prefix="/ai", tags=["ai assistance"])
DbSession = Annotated[Session, Depends(get_db)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
# Expensive endpoints (CLAUDE.md §9.1): per user, on top of the daily per-org cap.
ai_limiter = SlidingWindowLimiter("ai_assist", limit=60, window_seconds=600)


def _limited(ctx: OrgContext) -> None:
    ai_limiter.hit(str(ctx.user_id), "Too many AI requests. Please wait a few minutes.")


# --- Feature switches --------------------------------------------------------------------------


class FeatureOut(ResponseModel):
    name: str
    label: str
    enabled: bool


class FeaturesOut(ResponseModel):
    features: list[FeatureOut]
    provider: str
    calls_today: int
    daily_limit: int


class FeaturesIn(RequestModel):
    features: dict[str, bool]
    reason: Reason


def _features_out(db: Session, org: Organization) -> FeaturesOut:
    states = features.states(org)
    return FeaturesOut(
        features=[
            FeatureOut(name=n, label=lbl, enabled=states[n]) for n, lbl in features.FEATURES.items()
        ],
        provider=get_llm_provider().name,
        calls_today=features.calls_today(db, org.id),
        daily_limit=get_settings().ai_daily_call_limit_per_org,
    )


@router.get("/features", response_model=FeaturesOut)
def get_features(
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_READ))], db: DbSession
) -> FeaturesOut:
    return _features_out(db, db.get_one(Organization, ctx.organization_id))


@router.put("/features", response_model=FeaturesOut)
def put_features(
    body: FeaturesIn,
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_MANAGE))],
    db: DbSession,
) -> FeaturesOut:
    org = db.get_one(Organization, ctx.organization_id, with_for_update=True)
    features.set_states(db, ctx, org, body.features, body.reason)
    db.commit()
    return _features_out(db, org)


# --- Suggestions ---------------------------------------------------------------------------------


class SuggestionOut(ResponseModel):
    id: uuid.UUID
    feature: str
    entity_type: str
    entity_id: uuid.UUID
    target_key: str
    source: str
    status: str
    provider: str | None
    model: str | None
    prompt_version: str | None
    output: dict[str, Any]
    created_at: datetime


class SuggestionsOut(ResponseModel):
    suggestions: list[SuggestionOut]
    notes: list[str]


def _out(items: list[AISuggestion], notes: list[str] | None = None) -> SuggestionsOut:
    return SuggestionsOut(
        suggestions=[SuggestionOut(**lines.present(s)) for s in items], notes=notes or []
    )


# Who may see / act on suggestions for each kind of record.
_ACT = {"invoice": Permission.INVOICES_MANAGE, "quotation": Permission.SOURCING_MANAGE}
_SEE = {"invoice": Permission.INVOICES_READ, "quotation": Permission.REQUISITIONS_READ}


def _check_entity(db: Session, ctx: OrgContext, entity_type: str, entity_id: uuid.UUID) -> None:
    """Record-level access, exactly as the record's own endpoints enforce it."""
    if entity_type == "invoice":
        invoices.load_invoice(db, ctx, entity_id)
    elif entity_type == "quotation":
        sourcing.load_quotation(db, ctx, entity_id)
    else:
        raise NotFoundError("Suggestion not found")


@router.get("/suggestions", response_model=SuggestionsOut)
def list_suggestions(
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_READ))],
    db: DbSession,
    entity_type: Annotated[str, Query(pattern="^(invoice|quotation)$")],
    entity_id: uuid.UUID,
) -> SuggestionsOut:
    ctx.require(_SEE[entity_type])
    _check_entity(db, ctx, entity_type, entity_id)
    return _out(service.open_for(db, ctx.organization_id, entity_type, entity_id))


@router.post("/invoices/{invoice_id}/line-suggestions", response_model=SuggestionsOut)
def invoice_line_suggestions(
    invoice_id: uuid.UUID,
    ctx: Annotated[OrgContext, Depends(require(Permission.INVOICES_MANAGE))],
    db: DbSession,
) -> SuggestionsOut:
    _limited(ctx)
    result = lines.suggest_for_invoice(db, ctx, invoices.load_invoice(db, ctx, invoice_id))
    db.commit()
    return _out(result.suggestions, result.notes)


@router.post("/invoices/{invoice_id}/candidates", response_model=SuggestionsOut)
def invoice_candidates(
    invoice_id: uuid.UUID,
    ctx: Annotated[OrgContext, Depends(require(Permission.INVOICES_MANAGE))],
    db: DbSession,
) -> SuggestionsOut:
    _limited(ctx)
    result = candidates.suggest(db, ctx, invoices.load_invoice(db, ctx, invoice_id))
    db.commit()
    return _out(result.suggestions, result.notes)


@router.post("/quotations/{quotation_id}/line-suggestions", response_model=SuggestionsOut)
def quotation_line_suggestions(
    quotation_id: uuid.UUID,
    ctx: Annotated[OrgContext, Depends(require(Permission.SOURCING_MANAGE))],
    db: DbSession,
) -> SuggestionsOut:
    _limited(ctx)
    result = lines.suggest_for_quotation(db, ctx, sourcing.load_quotation(db, ctx, quotation_id))
    db.commit()
    return _out(result.suggestions, result.notes)


class AcceptIn(RequestModel):
    candidate_id: uuid.UUID | None = None  # vendor/PO candidate picked from the list


class DismissIn(RequestModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None


class DecisionOut(ResponseModel):
    suggestion: SuggestionOut
    entity_type: str
    entity_id: uuid.UUID


@router.post("/suggestions/{suggestion_id}/accept", response_model=DecisionOut)
def accept_suggestion(
    suggestion_id: uuid.UUID,
    body: AcceptIn,
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_READ))],
    db: DbSession,
) -> DecisionOut:
    s = service.load(db, ctx, suggestion_id)
    if s.entity_type not in _ACT:
        raise AppError("This suggestion is advice only; there is nothing to apply")
    ctx.require(_ACT[s.entity_type])
    service.ensure_open(s)
    features.require_enabled(db, ctx.organization_id, s.feature)
    if s.entity_type == "invoice":
        extra = (body.candidate_id,) if s.target_key == "purchase_order" else ()
        inv = invoices.lock_invoice(db, ctx, s.entity_id, extra)
        s = service.load(db, ctx, suggestion_id, for_update=True)
        if s.feature == lines.FEATURE:
            lines.accept_for_invoice(db, ctx, s, inv)
        else:
            if body.candidate_id is None:
                raise AppError("Pick one of the suggested candidates")
            candidates.accept(db, ctx, s, inv, body.candidate_id)
    else:
        q = sourcing.load_quotation(db, ctx, s.entity_id)
        reqs.load(db, ctx, q.requisition_id, for_update=True)  # same lock as manual mapping
        s = service.load(db, ctx, suggestion_id, for_update=True)
        lines.accept_for_quotation(db, ctx, s, q)
    db.commit()
    return DecisionOut(
        suggestion=SuggestionOut(**lines.present(s)),
        entity_type=s.entity_type,
        entity_id=s.entity_id,
    )


@router.post("/suggestions/{suggestion_id}/dismiss", response_model=DecisionOut)
def dismiss_suggestion(
    suggestion_id: uuid.UUID,
    body: DismissIn,
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_READ))],
    db: DbSession,
) -> DecisionOut:
    s = service.load(db, ctx, suggestion_id, for_update=True)
    if s.entity_type in _ACT:
        ctx.require(_ACT[s.entity_type])
        _check_entity(db, ctx, s.entity_type, s.entity_id)
    elif s.entity_type == "exception":
        ctx.require(Permission.EXCEPTIONS_READ)
        exceptions.load(db, ctx, s.entity_id)
    else:
        raise NotFoundError("Suggestion not found")
    service.decide(db, ctx, s, accepted=False, reason=body.reason or None)
    db.commit()
    return DecisionOut(
        suggestion=SuggestionOut(**lines.present(s)),
        entity_type=s.entity_type,
        entity_id=s.entity_id,
    )


# --- Advice ------------------------------------------------------------------------------------


class AdviceOut(ResponseModel):
    data: dict[str, Any] | None
    note: str | None
    source: str
    suggestion_id: uuid.UUID | None


def _advice(a: advice.Advice) -> AdviceOut:
    return AdviceOut(data=a.data, note=a.note, source=a.source, suggestion_id=a.suggestion_id)


@router.post("/exceptions/{exception_id}/summary", response_model=AdviceOut)
def exception_summary(
    exception_id: uuid.UUID,
    ctx: Annotated[OrgContext, Depends(require(Permission.EXCEPTIONS_READ))],
    db: DbSession,
) -> AdviceOut:
    _limited(ctx)
    result = advice.summarize(db, ctx, exceptions.load(db, ctx, exception_id))
    db.commit()
    return _advice(result)


@router.post("/exceptions/{exception_id}/polished-message", response_model=AdviceOut)
def polished_message(
    exception_id: uuid.UUID,
    ctx: Annotated[OrgContext, Depends(require(Permission.EXCEPTIONS_RESOLVE))],
    db: DbSession,
) -> AdviceOut:
    _limited(ctx)
    result = advice.polish_email(db, ctx, exceptions.load(db, ctx, exception_id))
    db.commit()
    return _advice(result)


@router.post("/requisitions/{req_id}/clarity-check", response_model=AdviceOut)
def requisition_clarity_check(
    req_id: uuid.UUID,
    ctx: Annotated[OrgContext, Depends(require(Permission.REQUISITIONS_READ))],
    db: DbSession,
) -> AdviceOut:
    _limited(ctx)
    result = advice.clarity_check(db, ctx, reqs.load(db, ctx, req_id))
    db.commit()
    return _advice(result)


class AskIn(RequestModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


class AskOut(ResponseModel):
    question: str
    tool: str | None
    answer: str
    rows: list[dict[str, Any]]
    citations: list[dict[str, Any]]
    note: str | None


@router.post("/ask", response_model=AskOut)
def ask_data(
    body: AskIn,
    ctx: Annotated[OrgContext, Depends(require(Permission.REPORTS_READ))],
    db: DbSession,
) -> AskOut:
    _limited(ctx)
    result = ask.ask(db, ctx, body.question)
    db.commit()
    return AskOut(
        question=result.question,
        tool=result.tool,
        answer=result.answer,
        rows=result.rows,
        citations=result.citations,
        note=result.note,
    )
