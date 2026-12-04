"""Requisition rules (CLAUDE.md §5.3). Pure and deterministic: the completeness
check asks the same clarifying questions every time, without any AI call."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from app.core.errors import AppError
from app.modules.requisitions.models import RequisitionStatus

S = RequisitionStatus


class RequisitionTransitionError(AppError):
    status_code = 409
    code = "invalid_state_transition"


ALLOWED: dict[RequisitionStatus, frozenset[RequisitionStatus]] = {
    S.DRAFT: frozenset({S.SUBMITTED, S.CANCELLED}),
    S.SUBMITTED: frozenset({S.PENDING_APPROVAL, S.NEEDS_INFORMATION, S.CANCELLED}),
    S.NEEDS_INFORMATION: frozenset({S.SUBMITTED, S.CANCELLED}),
    S.PENDING_APPROVAL: frozenset({S.APPROVED, S.REJECTED, S.NEEDS_INFORMATION, S.CANCELLED}),
    S.APPROVED: frozenset({S.SOURCING, S.CONVERTED, S.CANCELLED}),
    S.SOURCING: frozenset({S.CONVERTED, S.CANCELLED}),
    S.REJECTED: frozenset(),
    S.CONVERTED: frozenset(),
    S.CANCELLED: frozenset(),
}
EDITABLE = frozenset({S.DRAFT, S.NEEDS_INFORMATION})


def article(word: str) -> str:
    return "An" if word[:1].lower() in "aeiou" else "A"


def ensure_transition(current: RequisitionStatus, target: RequisitionStatus) -> None:
    if target not in ALLOWED[current]:
        raise RequisitionTransitionError(
            f"A requisition cannot move from {current.value} to {target.value}",
            details={"from": current.value, "to": target.value},
        )


@dataclass(frozen=True)
class LineFacts:
    line_number: int
    description: str
    quantity: Decimal
    unit_of_measure: str
    has_material: bool
    has_specifications: bool
    has_cost_code: bool
    estimated_unit_price: Decimal | None


@dataclass
class Completeness:
    blocking: list[str] = field(default_factory=list)  # must be fixed before submission
    suggestions: list[str] = field(default_factory=list)  # clarifications worth adding

    @property
    def ok(self) -> bool:
        return not self.blocking


def check_completeness(
    *,
    needed_by: date | None,
    delivery_location: str | None,
    justification: str | None,
    lines: list[LineFacts],
    today: date,
) -> Completeness:
    c = Completeness()
    if not lines:
        c.blocking.append("Add at least one line describing the material needed.")
    if needed_by is None:
        c.blocking.append("When is the material needed on site? Add a needed-by date.")
    elif needed_by < today:
        c.blocking.append("The needed-by date is in the past.")
    elif needed_by <= today + timedelta(days=3):
        c.suggestions.append("Needed within 3 days: say whether a partial delivery would help.")
    if not (delivery_location and delivery_location.strip()):
        c.blocking.append("Where should it be delivered (gate, floor, laydown area)?")
    for ln in lines:
        if not ln.description.strip():
            c.blocking.append(f"Line {ln.line_number}: describe the material.")
        if ln.quantity <= 0:
            c.blocking.append(f"Line {ln.line_number}: quantity must be greater than zero.")
        if not ln.unit_of_measure.strip():
            c.blocking.append(f"Line {ln.line_number}: give a unit (ea, cy, roll, ...).")
        if not ln.has_material and not ln.has_specifications:
            c.suggestions.append(
                f"Line {ln.line_number}: add specifications (grade, size, length) or pick a "
                "catalogue material so suppliers quote the right item."
            )
        if not ln.has_cost_code:
            c.suggestions.append(f"Line {ln.line_number}: procurement will need a cost code.")
    estimated = sum(
        (ln.quantity * (ln.estimated_unit_price or Decimal("0")) for ln in lines), Decimal("0")
    )
    if estimated >= Decimal("5000") and not (justification and justification.strip()):
        c.suggestions.append("Estimated value is $5,000 or more: add a short justification.")
    return c
