from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.modules.requisitions import rules
from app.modules.requisitions.models import RequisitionStatus as S
from app.modules.sourcing import compare

TODAY = date(2026, 12, 3)


def line(
    n: int = 1,
    *,
    material: bool = False,
    specs: bool = False,
    cost_code: bool = True,
    qty: str = "100",
    unit: str = "ea",
    price: str | None = None,
) -> rules.LineFacts:
    return rules.LineFacts(
        n,
        "W14x30 steel beam",
        D(qty),
        unit,
        material,
        specs,
        cost_code,
        D(price) if price else None,
    )


def test_transitions() -> None:
    rules.ensure_transition(S.DRAFT, S.SUBMITTED)
    rules.ensure_transition(S.NEEDS_INFORMATION, S.SUBMITTED)
    for src, dst in [
        (S.DRAFT, S.APPROVED),
        (S.REJECTED, S.SUBMITTED),
        (S.CONVERTED, S.SOURCING),
        (S.SUBMITTED, S.CONVERTED),
    ]:
        with pytest.raises(rules.RequisitionTransitionError):
            rules.ensure_transition(src, dst)


def test_completeness_blocks_and_suggests() -> None:
    c = rules.check_completeness(
        needed_by=None, delivery_location=" ", justification=None, lines=[], today=TODAY
    )
    assert not c.ok and len(c.blocking) == 3
    c = rules.check_completeness(
        needed_by=TODAY + timedelta(days=2),
        delivery_location="Gate 2",
        justification=None,
        lines=[line(price="120", cost_code=False)],
        today=TODAY,
    )
    assert c.ok
    assert any("specifications" in s for s in c.suggestions)
    assert any("cost code" in s for s in c.suggestions)
    assert any("3 days" in s for s in c.suggestions)
    assert any("justification" in s for s in c.suggestions)  # 100 x 120 >= 5,000
    past = rules.check_completeness(
        needed_by=TODAY - timedelta(days=1),
        delivery_location="x",
        justification=None,
        lines=[line(material=True)],
        today=TODAY,
    )
    assert past.blocking == ["The needed-by date is in the past."]


# --- Comparison -------------------------------------------------------------------------------

REQ = [compare.ReqLine(uuid.uuid4(), 1, "W14x30 steel beam", D("100"), "ea")]
NEEDED = TODAY + timedelta(days=14)


def quote(
    vendor: str,
    price: str,
    days: int | None,
    *,
    uom: str = "ea",
    valid: date | None = None,
    ok: bool = True,
    desc: str = "W14x30 beam",
    qty: str = "100",
) -> compare.QuoteFacts:
    return compare.QuoteFacts(
        uuid.uuid4(),
        vendor,
        ok,
        TODAY,
        valid,
        days,
        "Net 30",
        D("0"),
        D("0"),
        "received",
        [compare.QuoteLine(uuid.uuid4(), desc, D(qty), uom, D(price), None)],
    )


def test_story_recommendation_prefers_on_time_over_cheaper_late() -> None:
    abc, prairie, lake = (
        quote("ABC Steel", "120", 7),
        quote("Prairie", "118", 21),
        quote("Lakeshore", "125", 5),
    )
    result = compare.compare(REQ, NEEDED, [abc, prairie, lake], TODAY)
    assert result.recommended_id == abc.id
    text = " ".join(result.reasons)
    assert "Prairie is cheaper by 200.00 but delivers after the needed-by date" in text
    assert "Lakeshore costs 500.00 more" in text
    assert "recommendation only" in text
    by_id = {e.quotation_id: e for e in result.evaluations}
    assert by_id[abc.id].comparable_total == D("12000.00")
    assert by_id[prairie.id].on_time is False


def test_ineligible_quotes_are_never_recommended() -> None:
    expired = quote("Expired Co", "100", 3, valid=TODAY - timedelta(days=1))
    per_box = quote("Box Co", "90", 3, uom="box")
    unapproved = quote("New Co", "80", 3, ok=False)
    fine = quote("Fine Co", "130", 3)
    result = compare.compare(REQ, NEEDED, [expired, per_box, unapproved, fine], TODAY)
    assert result.recommended_id == fine.id
    assert {e.vendor_name for e in result.evaluations if not e.eligible} == {
        "Expired Co",
        "Box Co",
        "New Co",
    }


def test_no_on_time_quote_and_no_eligible_quote() -> None:
    late = compare.compare(REQ, NEEDED, [quote("A", "120", 30), quote("B", "110", 40)], TODAY)
    assert late.recommended_id is not None
    assert any("No quote meets the needed-by date" in r for r in late.reasons)
    none = compare.compare(REQ, NEEDED, [quote("A", "120", 3, uom="box")], TODAY)
    assert none.recommended_id is None


def test_short_quantity_is_flagged() -> None:
    result = compare.compare(REQ, NEEDED, [quote("A", "120", 3, qty="60")], TODAY)
    assert any("quotes 60 of 100" in i for i in result.evaluations[0].issues)


def test_line_mapping_never_guesses() -> None:
    two = [
        compare.ReqLine(uuid.uuid4(), 1, "Beam A", D("1"), "ea"),
        compare.ReqLine(uuid.uuid4(), 2, "Beam B", D("1"), "ea"),
    ]
    ql = [
        compare.QuoteLine(uuid.uuid4(), "Beam", D("1"), "ea", D("1"), None),
        compare.QuoteLine(uuid.uuid4(), "beam b", D("1"), "ea", D("1"), None),
    ]
    mapping = compare.map_lines(two, ql)
    assert mapping[ql[0].id] == (None, "unmatched")
    assert mapping[ql[1].id] == (two[1].id, "description")
