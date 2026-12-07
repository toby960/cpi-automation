"""Line matching assistant and supplier-wording learning (plan §2.1, §2.7).

Cheapest first, for each unmatched invoice/quote line:
1. alias  - wording a person already confirmed for this vendor (no AI);
2. rules  - deterministic similarity, when one candidate is clearly ahead (no AI);
3. ai     - only for lines still ambiguous, with the candidate lines of THAT PO /
            requisition only; the pick must be one of those ids or it is discarded.

A suggestion is only advice. Accepting sets the explicit line link through the normal
audited correction (which re-runs matching); quantity, price and tolerance checks stay
in the matching engine.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.tasks import LineMatchOut
from app.core.errors import ConflictError
from app.core.tenancy import OrgContext
from app.modules.ai_assist import features, service, validation
from app.modules.ai_assist.models import AISuggestion, SuggestionSource, VendorMaterial
from app.modules.invoices import service as invoices
from app.modules.invoices.models import EDITABLE_STATUSES, Invoice
from app.modules.matching import similarity
from app.modules.matching.engine import normalize_text
from app.modules.purchase_orders.models import PurchaseOrderLine
from app.modules.requisitions.models import Requisition, RequisitionLine
from app.modules.sourcing import service as sourcing
from app.modules.sourcing.models import Quotation

FEATURE = "line_matching"
MAX_AI_CANDIDATES = 30


@dataclass(frozen=True)
class Candidate:
    id: uuid.UUID
    number: int
    description: str
    unit: str | None
    material_id: uuid.UUID | None


@dataclass
class Outcome:
    suggestions: list[AISuggestion]
    notes: list[str]
    ai_calls: int = 0


def ai_shortlist(ranked: list[similarity.Ranked]) -> list[str]:
    """Candidates the model may choose from: no conflicting size/grade, best first."""
    return [r.id for r in ranked if not r.score.conflicts][:MAX_AI_CANDIDATES]


def _aliases(
    db: Session, organization_id: uuid.UUID, vendor_id: uuid.UUID | None
) -> dict[str, list[VendorMaterial]]:
    if vendor_id is None:
        return {}
    rows = db.scalars(
        select(VendorMaterial).where(
            VendorMaterial.organization_id == organization_id,
            VendorMaterial.vendor_id == vendor_id,
        )
    )
    out: dict[str, list[VendorMaterial]] = {}
    for r in rows:
        out.setdefault(r.description_normalized, []).append(r)
    return out


def _by_alias(
    description: str, aliases: dict[str, list[VendorMaterial]], candidates: list[Candidate]
) -> Candidate | None:
    hits: set[uuid.UUID] = set()
    for alias in aliases.get(normalize_text(description), []):
        for c in candidates:
            if normalize_text(c.description) == alias.internal_description_normalized or (
                alias.material_id and c.material_id == alias.material_id
            ):
                hits.add(c.id)
    if len(hits) != 1:
        return None  # never guess between candidates
    return next(c for c in candidates if c.id in hits)


def suggest(
    db: Session,
    ctx: OrgContext,
    *,
    entity_type: str,
    entity_id: uuid.UUID,
    entity_version: int | None,
    vendor_id: uuid.UUID | None,
    lines: list[tuple[uuid.UUID, int, str, str | None]],  # (id, number, description, unit)
    candidates: list[Candidate],
    use_ai: bool = True,
) -> Outcome:
    """Shared by invoices (PO lines) and quotations (requisition lines)."""
    out = Outcome([], [])
    if not candidates:
        out.notes.append("There are no candidate lines to compare with")
        return out
    aliases = _aliases(db, ctx.organization_id, vendor_id)
    by_id = {str(c.id): c for c in candidates}
    pending_ai: list[tuple[uuid.UUID, int, str, str | None, list[similarity.Ranked]]] = []
    for line_id, number, description, unit in lines:
        alias_hit = _by_alias(description, aliases, candidates)
        if alias_hit is not None:
            out.suggestions.append(
                _store(
                    db,
                    ctx,
                    entity_type,
                    entity_id,
                    entity_version,
                    line_id,
                    number,
                    description,
                    alias_hit,
                    SuggestionSource.ALIAS,
                    "This supplier used the same wording before and a person confirmed it.",
                    1.0,
                )
            )
            continue
        ranked = similarity.rank(description, [(str(c.id), c.description) for c in candidates])
        best = similarity.confident(ranked)
        if best is not None:
            shared = ", ".join(best.score.matched[:5])
            out.suggestions.append(
                _store(
                    db,
                    ctx,
                    entity_type,
                    entity_id,
                    entity_version,
                    line_id,
                    number,
                    description,
                    by_id[best.id],
                    SuggestionSource.RULES,
                    f"Same item attributes: {shared}.",
                    best.score.value,
                )
            )
            continue
        pending_ai.append((line_id, number, description, unit, ranked))

    for line_id, number, description, unit, ranked in pending_ai:
        if not use_ai:
            out.notes.append(f"Line {number}: no clear candidate (AI not used)")
            continue
        shortlist = ai_shortlist(ranked)
        if not shortlist:
            out.notes.append(f"Line {number}: every candidate has a different size or grade")
            continue
        site = service.CallSite(ctx, FEATURE, entity_type, entity_id)
        answer = service.call_model(
            db,
            site,
            "line_match",
            {
                "line": {"description": description, "unit": unit},
                "candidates": [
                    {"id": cid, "description": by_id[cid].description, "unit": by_id[cid].unit}
                    for cid in shortlist
                ],
            },
        )
        out.ai_calls += int(answer.called)
        if not isinstance(answer.output, LineMatchOut):
            out.notes.append(f"Line {number}: {answer.note or 'no AI answer'}")
            continue
        choice = validation.choice_in(answer.output.choice_id, shortlist)
        if choice is None:
            service.discard(
                db, site, answer, "no_fit" if answer.output.choice_id is None else "unknown_id"
            )
            out.notes.append(
                f"Line {number}: AI found no single matching line"
                if answer.output.choice_id is None
                else f"Line {number}: AI answer referred to a line it was not given; discarded"
            )
            continue
        out.suggestions.append(
            _store(
                db,
                ctx,
                entity_type,
                entity_id,
                entity_version,
                line_id,
                number,
                description,
                by_id[choice],
                SuggestionSource.AI,
                validation.clean_text(answer.output.reason, 300, single_line=True),
                round(answer.output.certainty, 3),
                answer,
            )
        )
    return out


def _store(
    db: Session,
    ctx: OrgContext,
    entity_type: str,
    entity_id: uuid.UUID,
    entity_version: int | None,
    line_id: uuid.UUID,
    number: int,
    description: str,
    target: Candidate,
    source: SuggestionSource,
    reason: str,
    score: float,
    answer: service.ModelAnswer | None = None,
) -> AISuggestion:
    return service.propose(
        db,
        ctx,
        feature=FEATURE,
        entity_type=entity_type,
        entity_id=entity_id,
        target_key=str(line_id),
        entity_version=entity_version,
        source=source,
        answer=answer,
        input_refs={"line_id": line_id, "candidate_id": target.id},
        output={
            "line_id": line_id,
            "line_number": number,
            "line_description": description,
            "target_id": target.id,
            "target_number": target.number,
            "target_description": target.description,
            "reason": reason,
            "score": score,
        },
    )


def learn_alias(
    db: Session,
    organization_id: uuid.UUID,
    vendor_id: uuid.UUID | None,
    vendor_description: str,
    target: Candidate,
    unit_price: Decimal | None,
    currency: str | None,
    on: date | None,
) -> None:
    """Remember the supplier's wording for the confirmed item (plan §2.7)."""
    if vendor_id is None:
        return
    key = normalize_text(vendor_description)
    internal = normalize_text(target.description)
    if not key or key == internal:
        return  # identical wording already matches without help
    row = db.scalars(
        select(VendorMaterial).where(
            VendorMaterial.organization_id == organization_id,
            VendorMaterial.vendor_id == vendor_id,
            VendorMaterial.description_normalized == key,
            VendorMaterial.internal_description_normalized == internal,
        )
    ).one_or_none()
    if row is None:
        db.add(
            VendorMaterial(
                organization_id=organization_id,
                vendor_id=vendor_id,
                material_id=target.material_id,
                vendor_description=vendor_description[:500],
                description_normalized=key[:500],
                internal_description=target.description[:500],
                internal_description_normalized=internal[:500],
                last_known_unit_price=unit_price,
                currency=currency,
                last_price_date=on,
                times_confirmed=1,
            )
        )
    else:
        row.times_confirmed += 1
        row.last_known_unit_price = unit_price or row.last_known_unit_price
        row.last_price_date = on or row.last_price_date
    db.flush()


# --- Invoices ------------------------------------------------------------------------------------


def _po_candidates(db: Session, inv: Invoice) -> list[Candidate]:
    if inv.purchase_order_id is None:
        return []
    return [
        Candidate(pl.id, pl.line_number, pl.description, pl.unit_of_measure, pl.material_id)
        for pl in db.scalars(
            select(PurchaseOrderLine)
            .where(
                PurchaseOrderLine.organization_id == inv.organization_id,
                PurchaseOrderLine.purchase_order_id == inv.purchase_order_id,
            )
            .order_by(PurchaseOrderLine.line_number)
        )
    ]


def suggest_for_invoice(db: Session, ctx: OrgContext, inv: Invoice) -> Outcome:
    features.require_enabled(db, ctx.organization_id, FEATURE)
    if inv.status not in EDITABLE_STATUSES:
        raise ConflictError(f"A {inv.status.value} invoice cannot be changed")
    if inv.purchase_order_id is None:
        return Outcome([], ["Link a purchase order first; lines are matched within that PO only"])
    unmatched = [
        (ln.id, ln.line_number, ln.description, ln.unit_of_measure)
        for ln in invoices.lines_of(db, inv)
        if ln.purchase_order_line_id is None
    ]
    if not unmatched:
        return Outcome([], ["Every line is already matched to a PO line"])
    return suggest(
        db,
        ctx,
        entity_type="invoice",
        entity_id=inv.id,
        entity_version=inv.version,
        vendor_id=inv.vendor_id,
        lines=unmatched,
        candidates=_po_candidates(db, inv),
    )


def accept_for_invoice(db: Session, ctx: OrgContext, s: AISuggestion, inv: Invoice) -> None:
    """Apply as an authorized correction (audited, re-matched), then learn the wording."""
    service.ensure_open(s)
    if s.entity_version != inv.version:
        service.expire(db, ctx, s, "Invoice changed after the suggestion was made")
        db.commit()
        raise ConflictError("The invoice changed since this suggestion was made; ask again")
    line_id = uuid.UUID(s.output_json["line_id"])
    target_id = uuid.UUID(s.output_json["target_id"])
    candidates = {c.id: c for c in _po_candidates(db, inv)}
    current = invoices.lines_of(db, inv)
    line = next((ln for ln in current if ln.id == line_id), None)
    if target_id not in candidates or line is None or line.purchase_order_line_id is not None:
        service.expire(db, ctx, s, "The line or PO line no longer exists or is already matched")
        db.commit()
        raise ConflictError("This suggestion no longer applies; ask again")
    service.decide(db, ctx, s, accepted=True, detail={"line": line.line_number})
    new_lines = [
        invoices.LineIn(
            description=ln.description,
            quantity=ln.quantity,
            unit_price=ln.unit_price,
            unit_of_measure=ln.unit_of_measure,
            line_total=ln.line_total,
            purchase_order_line_id=target_id if ln.id == line_id else ln.purchase_order_line_id,
            material_id=ln.material_id,
            cost_code_id=ln.cost_code_id,
        )
        for ln in current
    ]
    learn_alias(
        db,
        inv.organization_id,
        inv.vendor_id,
        line.description,
        candidates[target_id],
        line.unit_price,
        inv.currency,
        inv.invoice_date,
    )
    siblings = [
        o
        for o in service.open_for(db, inv.organization_id, "invoice", inv.id, FEATURE)
        if o.id != s.id
    ]
    invoices.update(db, ctx, inv, inv.version, {}, new_lines)
    _carry_over(db, ctx, inv, siblings)


def _carry_over(db: Session, ctx: OrgContext, inv: Invoice, siblings: list[AISuggestion]) -> None:
    """A correction re-creates the invoice lines (new ids) and bumps the version. Keep the
    other open suggestions usable when their line is still unmatched: re-point them to the
    line with the same number. Anything else expires."""
    now_lines = {ln.line_number: ln for ln in invoices.lines_of(db, inv)}
    po_line_ids = {str(c.id) for c in _po_candidates(db, inv)}
    for o in siblings:
        ln = now_lines.get(int(o.output_json.get("line_number", 0)))
        if (
            ln is None
            or ln.purchase_order_line_id is not None
            or ln.description != o.output_json.get("line_description")
            or str(o.output_json.get("target_id")) not in po_line_ids
        ):
            service.expire(db, ctx, o, "Invoice changed after the suggestion was made")
            continue
        o.output_json = {**o.output_json, "line_id": str(ln.id)}
        o.input_refs_json = {**o.input_refs_json, "line_id": str(ln.id)}
        o.target_key = str(ln.id)
        o.entity_version = inv.version
    db.flush()


# --- Quotations ----------------------------------------------------------------------------------


def _req_candidates(db: Session, q: Quotation) -> list[Candidate]:
    req = db.scalars(
        select(Requisition).where(
            Requisition.organization_id == q.organization_id, Requisition.id == q.requisition_id
        )
    ).one()
    return [
        Candidate(rl.id, rl.line_number, rl.description, rl.unit_of_measure, rl.material_id)
        for rl in db.scalars(
            select(RequisitionLine)
            .where(RequisitionLine.requisition_id == req.id)
            .order_by(RequisitionLine.line_number)
        )
    ]


def suggest_for_quotation(db: Session, ctx: OrgContext, q: Quotation) -> Outcome:
    features.require_enabled(db, ctx.organization_id, FEATURE)
    unmatched = [
        (ln.id, ln.line_number, ln.description, ln.unit_of_measure)
        for ln in sourcing.quote_lines(db, q)
        if ln.requisition_line_item_id is None
    ]
    if not unmatched:
        return Outcome([], ["Every quote line is already matched to a requested item"])
    return suggest(
        db,
        ctx,
        entity_type="quotation",
        entity_id=q.id,
        entity_version=None,
        vendor_id=q.vendor_id,
        lines=unmatched,
        candidates=_req_candidates(db, q),
    )


def accept_for_quotation(db: Session, ctx: OrgContext, s: AISuggestion, q: Quotation) -> None:
    service.ensure_open(s)
    line_id = uuid.UUID(s.output_json["line_id"])
    target_id = uuid.UUID(s.output_json["target_id"])
    candidates = {c.id: c for c in _req_candidates(db, q)}
    line = next((ln for ln in sourcing.quote_lines(db, q) if ln.id == line_id), None)
    if target_id not in candidates or line is None or line.requisition_line_item_id is not None:
        service.expire(db, ctx, s, "The quote line is already matched or no longer exists")
        db.commit()
        raise ConflictError("This suggestion no longer applies; ask again")
    service.decide(db, ctx, s, accepted=True, detail={"line": line.line_number})
    sourcing.map_quote_line(db, ctx, q, line_id, target_id)
    learn_alias(
        db,
        q.organization_id,
        q.vendor_id,
        line.description,
        candidates[target_id],
        line.unit_price,
        q.currency,
        q.quote_date,
    )


def present(s: AISuggestion) -> dict[str, Any]:
    return {
        "id": s.id,
        "feature": s.feature,
        "entity_type": s.entity_type,
        "entity_id": s.entity_id,
        "target_key": s.target_key,
        "source": s.source,
        "status": s.status,
        "provider": s.provider,
        "model": s.model,
        "prompt_version": s.prompt_version,
        "output": s.output_json,
        "created_at": s.created_at,
    }
