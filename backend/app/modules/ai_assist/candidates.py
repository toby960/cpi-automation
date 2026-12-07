"""Vendor and purchase-order candidate suggestions (plan §2.2).

Deterministic scoring first (name similarity; open POs of that vendor with remaining
value, line wording and dates near the invoice). The model is asked only to re-rank
when the top two scores are close, and may only reorder the ids it was given.

Nothing is linked until a person picks a candidate: a suggestion is never stored as
the invoice's vendor or PO (scenario 6: never invent a PO).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.tasks import RerankOut
from app.core.errors import ConflictError
from app.core.money import quantize_amount
from app.core.tenancy import OrgContext
from app.modules.ai_assist import features, service, validation
from app.modules.ai_assist.models import AISuggestion, SuggestionSource
from app.modules.invoices import service as invoices
from app.modules.invoices.models import BILLABLE_STATUSES, EDITABLE_STATUSES, Invoice, InvoiceLine
from app.modules.matching import similarity
from app.modules.purchase_orders.models import POStatus, PurchaseOrder, PurchaseOrderLine
from app.modules.vendors.models import Vendor, VendorStatus

FEATURE = "vendor_po_candidates"
ZERO = Decimal("0")
MAX_CANDIDATES = 3
MIN_VENDOR_SCORE = 0.5
MIN_PO_SCORE = 0.3
MIN_WORDING = 0.15  # at least some of the billed items must look like this PO's items
CLOSE_CALL = 0.1  # top two within this: ask the model to re-rank
BILLABLE_PO = (
    POStatus.SENT,
    POStatus.ACKNOWLEDGED,
    POStatus.PARTIALLY_RECEIVED,
    POStatus.FULLY_RECEIVED,
)


@dataclass
class Scored:
    id: uuid.UUID
    label: str
    score: float
    facts: dict[str, Any] = field(default_factory=dict)
    reason: str = ""


@dataclass
class Outcome:
    suggestions: list[AISuggestion]
    notes: list[str]


def vendor_candidates(db: Session, organization_id: uuid.UUID, printed: str | None) -> list[Scored]:
    if not printed:
        return []
    scored = []
    for v in db.scalars(
        select(Vendor).where(
            Vendor.organization_id == organization_id, Vendor.status == VendorStatus.ACTIVE
        )
    ):
        score = max(
            similarity.vendor_score(printed, v.display_name),
            similarity.vendor_score(printed, v.legal_name),
        )
        if score >= MIN_VENDOR_SCORE:
            scored.append(
                Scored(
                    v.id,
                    v.display_name,
                    score,
                    {"vendor_code": v.vendor_code, "legal_name": v.legal_name},
                    f"Name similarity {round(score * 100)}% to '{printed}'.",
                )
            )
    return sorted(scored, key=lambda s: -s.score)[:MAX_CANDIDATES]


def _billed_by_others(
    db: Session, inv: Invoice, po_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Decimal]:
    rows = db.execute(
        select(InvoiceLine.purchase_order_line_id, InvoiceLine.quantity)
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .where(
            Invoice.organization_id == inv.organization_id,
            Invoice.purchase_order_id.in_(po_ids),
            Invoice.id != inv.id,
            Invoice.status.in_(BILLABLE_STATUSES),
            InvoiceLine.purchase_order_line_id.is_not(None),
        )
    ).all()
    billed: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for line_id, qty in rows:
        if line_id is not None:
            billed[line_id] += qty
    return billed


def po_candidates(db: Session, inv: Invoice, vendor_id: uuid.UUID) -> list[Scored]:
    pos = list(
        db.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.organization_id == inv.organization_id,
                PurchaseOrder.vendor_id == vendor_id,
                PurchaseOrder.status.in_(BILLABLE_PO),
                PurchaseOrder.sent_revision.is_not(None),
            )
        )
    )
    if not pos:
        return []
    po_lines: dict[uuid.UUID, list[PurchaseOrderLine]] = defaultdict(list)
    for pl in db.scalars(
        select(PurchaseOrderLine).where(
            PurchaseOrderLine.organization_id == inv.organization_id,
            PurchaseOrderLine.purchase_order_id.in_([p.id for p in pos]),
        )
    ):
        po_lines[pl.purchase_order_id].append(pl)
    billed = _billed_by_others(db, inv, [p.id for p in pos])
    inv_lines = invoices.lines_of(db, inv)
    total = inv.total_amount
    out: list[Scored] = []
    for po in pos:
        lines = po_lines[po.id]
        remaining_qty = sum(
            (
                max(ZERO, pl.quantity_ordered - pl.quantity_cancelled - billed[pl.id])
                for pl in lines
            ),
            ZERO,
        )
        remaining_value = quantize_amount(
            sum(
                (
                    max(ZERO, pl.quantity_ordered - pl.quantity_cancelled - billed[pl.id])
                    * pl.unit_price
                    for pl in lines
                ),
                ZERO,
            )
        )
        if remaining_qty <= 0:
            continue  # fully billed: cannot be the PO for a new bill
        # Wording: how well each invoice line finds a line on this PO.
        wording = (
            sum(
                max(
                    (similarity.score(il.description, pl.description).value for pl in lines),
                    default=0.0,
                )
                for il in inv_lines
            )
            / len(inv_lines)
            if inv_lines
            else 0.0
        )
        if inv_lines and wording < MIN_WORDING:
            continue  # amount and date alone are not evidence: never suggest an unrelated PO
        # Amount: a partial bill below the remaining value is normal; above it is not.
        if remaining_value <= 0:
            amount_fit = 0.0
        elif total <= remaining_value * Decimal("1.02"):
            amount_fit = float(Decimal("1") - (remaining_value - total) / remaining_value / 2)
        else:
            amount_fit = max(0.0, float(Decimal("1") - (total - remaining_value) / total * 2))
        date_fit = 0.5
        if inv.invoice_date:
            date_fit = (
                1.0
                if po.order_date <= inv.invoice_date <= po.order_date + timedelta(days=180)
                else 0.2
            )
        score = round(0.5 * wording + 0.35 * max(0.0, amount_fit) + 0.15 * date_fit, 3)
        if score < MIN_PO_SCORE:
            continue
        out.append(
            Scored(
                po.id,
                po.po_number,
                score,
                {
                    "po_number": po.po_number,
                    "order_date": po.order_date,
                    "status": po.status,
                    "po_total": po.total_amount,
                    "remaining_quantity": remaining_qty,
                    "remaining_value": remaining_value,
                    "invoice_total": total,
                    "wording_match": round(wording, 2),
                },
                f"Remaining value {remaining_value} vs invoice {total}; "
                f"line wording match {round(wording * 100)}%.",
            )
        )
    return sorted(out, key=lambda s: -s.score)[:MAX_CANDIDATES]


def _maybe_rerank(
    db: Session,
    ctx: OrgContext,
    inv_id: uuid.UUID,
    kind: str,
    subject: dict[str, Any],
    ranked: list[Scored],
) -> tuple[list[Scored], service.ModelAnswer | None, str | None]:
    """Ask the model only when the deterministic call is close; keep only known ids."""
    if len(ranked) < 2 or ranked[0].score - ranked[1].score > CLOSE_CALL:
        return ranked, None, None
    answer = service.call_model(
        db,
        service.CallSite(ctx, FEATURE, "invoice", inv_id),
        "candidate_rerank",
        {
            "kind": kind,
            "subject": subject,
            "candidates": [
                {
                    "id": str(c.id),
                    "summary": c.label,
                    "facts": c.facts,
                    "score": c.score,
                    "closest_on": c.reason,
                }
                for c in ranked
            ],
        },
    )
    if not isinstance(answer.output, RerankOut):
        return ranked, answer, answer.note
    by_id = {str(c.id): c for c in ranked}
    order: list[Scored] = []
    for item in answer.output.ranking:
        cid = validation.choice_in(item.id, by_id)
        if cid and by_id[cid] not in order:
            by_id[cid].reason = (
                f"{by_id[cid].reason} AI: "
                f"{validation.clean_text(item.reason, 200, single_line=True)}"
            )
            order.append(by_id[cid])
    order += [c for c in ranked if c not in order]  # ids the model dropped keep their rank
    return order, answer, None


def _store(
    db: Session,
    ctx: OrgContext,
    inv: Invoice,
    target: str,
    ranked: list[Scored],
    answer: service.ModelAnswer | None,
) -> AISuggestion:
    return service.propose(
        db,
        ctx,
        feature=FEATURE,
        entity_type="invoice",
        entity_id=inv.id,
        target_key=target,
        entity_version=inv.version,
        source=SuggestionSource.AI if answer and answer.output else SuggestionSource.RULES,
        answer=answer if answer and answer.output else None,
        input_refs={"candidate_ids": [c.id for c in ranked]},
        output={
            "kind": target,
            "candidates": [
                {
                    "id": c.id,
                    "label": c.label,
                    "score": c.score,
                    "facts": c.facts,
                    "reason": c.reason,
                }
                for c in ranked
            ],
        },
    )


def suggest(db: Session, ctx: OrgContext, inv: Invoice) -> Outcome:
    features.require_enabled(db, ctx.organization_id, FEATURE)
    if inv.status not in EDITABLE_STATUSES:
        raise ConflictError(f"A {inv.status.value} invoice cannot be changed")
    out = Outcome([], [])
    vendor_id = inv.vendor_id
    if vendor_id is None:
        ranked = vendor_candidates(db, inv.organization_id, inv.vendor_name_extracted)
        ranked, answer, note = _maybe_rerank(
            db, ctx, inv.id, "vendor", {"printed_vendor_name": inv.vendor_name_extracted}, ranked
        )
        if note:
            out.notes.append(note)
        if ranked:
            out.suggestions.append(_store(db, ctx, inv, "vendor", ranked, answer))
            vendor_id = ranked[0].id  # only to look for POs; nothing is linked
        else:
            out.notes.append("No active vendor has a similar name")
    if inv.purchase_order_id is None and not inv.non_po_confirmed:
        if vendor_id is None:
            out.notes.append("Select the vendor first to look for its purchase orders")
        else:
            ranked = po_candidates(db, inv, vendor_id)
            ranked, answer, note = _maybe_rerank(
                db,
                ctx,
                inv.id,
                "purchase_order",
                {
                    "invoice_total": str(inv.total_amount),
                    "invoice_date": str(inv.invoice_date),
                    "lines": [ln.description for ln in invoices.lines_of(db, inv)][:20],
                },
                ranked,
            )
            if note:
                out.notes.append(note)
            if ranked:
                out.suggestions.append(_store(db, ctx, inv, "purchase_order", ranked, answer))
            else:
                out.notes.append(
                    "No open purchase order of this vendor fits; the invoice may be non-PO"
                )
    return out


def accept(
    db: Session, ctx: OrgContext, s: AISuggestion, inv: Invoice, candidate_id: uuid.UUID
) -> None:
    service.ensure_open(s)
    if s.entity_version != inv.version:
        service.expire(db, ctx, s, "Invoice changed after the suggestion was made")
        db.commit()
        raise ConflictError("The invoice changed since this suggestion was made; ask again")
    allowed = {str(c["id"]) for c in s.output_json.get("candidates", [])}
    if str(candidate_id) not in allowed:
        raise ConflictError("Pick one of the suggested candidates")
    field_name = "vendor_id" if s.target_key == "vendor" else "purchase_order_id"
    if getattr(inv, field_name) is not None:
        service.expire(db, ctx, s, f"The invoice already has a {s.target_key}")
        db.commit()
        raise ConflictError("This suggestion no longer applies")
    rank = [str(c["id"]) for c in s.output_json["candidates"]].index(str(candidate_id)) + 1
    service.decide(db, ctx, s, accepted=True, detail={"candidate_id": candidate_id, "rank": rank})
    invoices.update(db, ctx, inv, inv.version, {field_name: candidate_id}, None)
    for other in service.open_for(db, inv.organization_id, "invoice", inv.id, FEATURE):
        service.expire(db, ctx, other, "Invoice changed after the suggestion was made")
