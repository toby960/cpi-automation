"""Advice-only features: exception summary (§2.3), requisition clarity check (§2.4) and
supplier email polish (§2.5). None of them changes a record or blocks a workflow.

- A summary may only quote numbers that appear in the stored evidence; otherwise it is
  withheld. The same exception (same fingerprint) reuses its summary: no second call.
- Requisition questions see only descriptions, quantities and specifications (no
  prices), are never stored as procurement questions, and never block submission.
- A polished email must keep every reference and amount of the template draft verbatim
  and add no new numbers; otherwise the template is kept. A person still edits and sends.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.ai.tasks import EmailPolishOut, ExceptionSummaryOut, RequisitionQuestionsOut
from app.core.tenancy import OrgContext
from app.modules.ai_assist import features, service, validation
from app.modules.exceptions import service as exceptions
from app.modules.exceptions.models import WorkException
from app.modules.requisitions import service as reqs
from app.modules.requisitions.models import Requisition

NEXT_STEP_LABELS = {
    "contact_supplier": "Contact the supplier",
    "check_delivery_with_site": "Check the delivery with the site",
    "accept_within_authority": "Accept the difference (within your authority)",
    "reject_invoice": "Reject the invoice",
    "correct_invoice_data": "Correct the invoice data",
    "link_purchase_order": "Link the purchase order",
}


@dataclass
class Advice:
    data: dict[str, Any] | None
    note: str | None
    source: str  # "ai" | "cached" | "none"
    suggestion_id: uuid.UUID | None = None


# --- 2.3 Exception summary ------------------------------------------------------------------------


def summarize(db: Session, ctx: OrgContext, exc: WorkException) -> Advice:
    features.require_enabled(db, ctx.organization_id, "exception_summary")
    for cached in service.open_for(
        db, ctx.organization_id, "exception", exc.id, "exception_summary", exc.fingerprint
    ):
        return Advice(cached.output_json, None, "cached", cached.id)
    exc_id, fingerprint = exc.id, exc.fingerprint
    facts = {
        "type": exc.exception_type,
        "title": exc.title,
        "description": exc.description,
        "evidence": exc.evidence_json,
        "amount_at_risk": exc.amount_at_risk,
    }
    site = service.CallSite(ctx, "exception_summary", "exception", exc_id)
    answer = service.call_model(db, site, "exception_summary", facts)
    if not isinstance(answer.output, ExceptionSummaryOut):
        return Advice(None, answer.note, "none")
    text = validation.clean_text(answer.output.summary, 400)
    allowed = validation.evidence_numbers(facts)
    invented = validation.unsupported_numbers(text, allowed)
    if invented:
        service.discard(db, site, answer, "invented_numbers", {"numbers": invented})
        return Advice(
            None, "The AI summary quoted a number not in the evidence and was withheld", "none"
        )
    data = {
        "summary": text,
        "next_step": answer.output.next_step,
        "next_step_label": NEXT_STEP_LABELS[answer.output.next_step],
    }
    s = service.record_call(
        db,
        ctx,
        feature="exception_summary",
        entity_type="exception",
        entity_id=exc_id,
        answer=answer,
        output=data,
        target_key=fingerprint,
    )
    return Advice(data, None, "ai", s.id)


# --- 2.4 Requisition clarity check ----------------------------------------------------------------


def clarity_check(db: Session, ctx: OrgContext, req: Requisition) -> Advice:
    features.require_enabled(db, ctx.organization_id, "requisition_check")
    lines = reqs.lines_of(db, req)
    numbers = {ln.line_number for ln in lines}
    # Only what a supplier needs to quote the right item: never prices.
    facts = {
        "lines": [
            {
                "line_number": ln.line_number,
                "description": ln.description,
                "quantity": str(ln.quantity),
                "unit": ln.unit_of_measure,
                "specifications": ln.specifications_json or {},
            }
            for ln in lines
        ]
    }
    req_id = req.id
    site = service.CallSite(ctx, "requisition_check", "requisition", req_id)
    answer = service.call_model(db, site, "requisition_questions", facts)
    if not isinstance(answer.output, RequisitionQuestionsOut):
        return Advice(None, answer.note, "none")
    questions = []
    for q in answer.output.questions[:3]:
        text = validation.clean_text(q.question, 200, single_line=True)
        if text:
            questions.append(
                {
                    "line_number": q.line_number if q.line_number in numbers else None,
                    "question": text,
                }
            )
    data = {"questions": questions}
    s = service.record_call(
        db,
        ctx,
        feature="requisition_check",
        entity_type="requisition",
        entity_id=req_id,
        answer=answer,
        output=data,
    )
    return Advice(
        data, None if questions else "No questions: the request looks specific", "ai", s.id
    )


# --- 2.5 Supplier email polish --------------------------------------------------------------------


def polish_email(db: Session, ctx: OrgContext, exc: WorkException) -> Advice:
    features.require_enabled(db, ctx.organization_id, "email_polish")
    exceptions.ensure_supplier_contact_allowed(exc)
    draft = exceptions.supplier_draft(db, exc)
    template = {"recipient": draft.recipient, "subject": draft.subject, "body": draft.body}
    # Facts that must survive verbatim: references in the subject, and every number.
    facts = sorted(
        {
            tok
            for tok in draft.subject.replace("(", " ").replace(")", " ").split()
            if any(c.isdigit() for c in tok)
        }
    )
    exc_id = exc.id
    site = service.CallSite(ctx, "email_polish", "exception", exc_id)
    answer = service.call_model(
        db,
        site,
        "email_polish",
        {"draft": {"subject": draft.subject, "body": draft.body}, "required_facts": facts},
    )
    if not isinstance(answer.output, EmailPolishOut):
        return Advice({**template, "polished": False}, answer.note, "none")
    subject = validation.clean_text(answer.output.subject, 300, single_line=True)
    body = validation.clean_text(answer.output.body, 5000)
    lost = validation.missing_facts(f"{subject}\n{body}", facts)
    lost_numbers = sorted(validation.numbers_in(draft.body) - validation.numbers_in(body))
    added = validation.unsupported_numbers(
        f"{subject}\n{body}", validation.numbers_in(f"{draft.subject}\n{draft.body}")
    )
    if lost or lost_numbers or added or len(subject) < 3 or len(body) < 10:
        service.discard(
            db, site, answer, "facts_changed", {"lost": lost + lost_numbers, "added": added}
        )
        return Advice(
            {**template, "polished": False},
            "The rewrite changed or dropped a fact, so the template draft is kept",
            "none",
        )
    data = {**template, "subject": subject, "body": body, "polished": True}
    s = service.record_call(
        db,
        ctx,
        feature="email_polish",
        entity_type="exception",
        entity_id=exc_id,
        answer=answer,
        output={"subject": subject, "body": body},
    )
    return Advice(data, None, "ai", s.id)
