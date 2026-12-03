from __future__ import annotations

import uuid
from dataclasses import replace
from decimal import Decimal as D

from app.modules.matching.engine import (
    DuplicateCandidate,
    InvoiceFacts,
    InvoiceLineFacts,
    POFacts,
    Policy,
    POLineFacts,
    evaluate,
    normalize_invoice_number,
)

VENDOR = uuid.uuid4()
PO_LINE = uuid.uuid4()


def po(
    accepted: str = "75",
    previously_billed: str = "0",
    price: str = "120.00",
    ordered: str = "100",
    **kw: object,
) -> POFacts:
    line = POLineFacts(
        PO_LINE,
        1,
        "W12x26 steel beam",
        None,
        "ea",
        D(price),
        D(ordered),
        D("0"),
        D(accepted),
        D(previously_billed),
    )
    base = POFacts(
        uuid.uuid4(), "PO-2026-0001", "partially_received", VENDOR, "USD", 1, True, (line,)
    )
    return replace(base, **kw)  # type: ignore[arg-type]


def invoice(
    qty: str = "75",
    price: str = "120.00",
    total: str | None = None,
    lines: tuple[InvoiceLineFacts, ...] | None = None,
    **kw: object,
) -> InvoiceFacts:
    line_total = (D(qty) * D(price)).quantize(D("0.01"))
    lines = lines or (
        InvoiceLineFacts(
            uuid.uuid4(), 1, "Steel beam", D(qty), "ea", D(price), line_total, None, None
        ),
    )
    line_sum = sum((ln.line_total for ln in lines), D("0"))
    base = InvoiceFacts(
        VENDOR,
        "ABC Steel Supply",
        "PO-2026-0001",
        "USD",
        line_sum,
        D("0"),
        D("0"),
        D("0"),
        D(total) if total else line_sum,
        False,
        lines,
    )
    return replace(base, **kw)  # type: ignore[arg-type]


def types(result) -> list[str]:  # type: ignore[no-untyped-def]
    return sorted(f.type for f in result.findings)


def test_scenario_1_and_2_partial_delivery_matches() -> None:
    result = evaluate(invoice("75"), po(accepted="75"), Policy(), [])
    assert result.findings == []
    assert result.match_type == "three_way"
    line = result.line_results[0]
    assert (line.mapping, line.accepted, line.cumulative_billed, line.quantity_variance) == (
        "single_line",
        D("75"),
        D("75"),
        D("0"),
    )


def test_scenario_3_quantity_mismatch_is_25_units() -> None:
    result = evaluate(invoice("100"), po(accepted="75"), Policy(), [])
    assert types(result) == ["quantity_variance"]
    finding = result.findings[0]
    assert finding.evidence["variance"] == D("25")
    assert finding.amount_at_risk == D("3000.00")
    assert finding.blocking


def test_cumulative_overbilling_across_invoices() -> None:
    # 75 accepted, 50 already billed on an earlier invoice, this one bills 30 -> 5 over.
    result = evaluate(invoice("30"), po(accepted="75", previously_billed="50"), Policy(), [])
    assert types(result) == ["quantity_variance"]
    assert result.findings[0].evidence["variance"] == D("5")
    ok = evaluate(invoice("25"), po(accepted="75", previously_billed="50"), Policy(), [])
    assert ok.findings == []


def test_missing_delivery_when_nothing_accepted() -> None:
    result = evaluate(invoice("10"), po(accepted="0"), Policy(), [])
    assert types(result) == ["missing_delivery"]


def test_scenario_4_price_variance_above_2_percent() -> None:
    result = evaluate(invoice("75", price="126.00"), po(), Policy(), [])
    assert types(result) == ["price_variance"]
    f = result.findings[0]
    assert f.evidence["variance_pct"] == D("5.00")
    assert f.amount_at_risk == D("450.00")


def test_price_within_tolerance_and_favourable_price_pass() -> None:
    assert evaluate(invoice("75", price="122.40"), po(), Policy(), []).findings == []  # +2.00%
    assert evaluate(invoice("75", price="110.00"), po(), Policy(), []).findings == []
    assert types(evaluate(invoice("75", price="122.41"), po(), Policy(), [])) == ["price_variance"]


def test_absolute_price_tolerance() -> None:
    policy = Policy(price_tolerance_pct=D("0"), price_tolerance_amount=D("0.50"))
    assert evaluate(invoice("75", price="120.50"), po(), policy, []).findings == []
    assert types(evaluate(invoice("75", price="120.51"), po(), policy, [])) == ["price_variance"]


def test_scenario_5_duplicate_flagged() -> None:
    dup = DuplicateCandidate(uuid.uuid4(), "INV-2026-1048", D("9000.00"), "pending_approval")
    result = evaluate(invoice("75"), po(), Policy(), [dup])
    assert types(result) == ["duplicate_invoice"]


def test_scenario_6_missing_po_is_not_guessed() -> None:
    result = evaluate(invoice("75", purchase_order_number_extracted=None), None, Policy(), [])
    assert result.match_type == "non_po"
    assert types(result) == ["missing_po"]
    confirmed = evaluate(
        invoice("75", purchase_order_number_extracted=None, non_po_confirmed=True),
        None,
        Policy(),
        [],
    )
    assert confirmed.findings == []


def test_po_number_that_does_not_exist() -> None:
    result = evaluate(invoice("75", purchase_order_number_extracted="PO-9999"), None, Policy(), [])
    assert types(result) == ["po_not_found"]


def test_total_and_line_arithmetic() -> None:
    result = evaluate(invoice("75", total="9100.00"), po(), Policy(), [])
    assert types(result) == ["total_mismatch"]
    bad_line = InvoiceLineFacts(
        uuid.uuid4(), 1, "Beam", D("75"), "ea", D("120"), D("9001.00"), None, None
    )
    assert "line_arithmetic" in types(evaluate(invoice(lines=(bad_line,)), po(), Policy(), []))


def test_vendor_currency_and_po_validity() -> None:
    other_vendor = evaluate(invoice("75", vendor_id=uuid.uuid4()), po(), Policy(), [])
    assert types(other_vendor) == ["vendor_mismatch"]
    assert "unknown_vendor" in types(evaluate(invoice("75", vendor_id=None), po(), Policy(), []))
    assert types(evaluate(invoice("75", currency="CAD"), po(), Policy(), [])) == [
        "currency_mismatch"
    ]
    assert "po_invalid" in types(evaluate(invoice("75"), po(status="cancelled"), Policy(), []))


def test_ambiguous_lines_are_not_auto_mapped() -> None:
    l1 = POLineFacts(
        uuid.uuid4(), 1, "Beam", None, "ea", D("120"), D("10"), D("0"), D("10"), D("0")
    )
    l2 = POLineFacts(
        uuid.uuid4(), 2, "Beam", None, "ea", D("120"), D("10"), D("0"), D("10"), D("0")
    )
    inv = invoice(
        lines=(
            InvoiceLineFacts(
                uuid.uuid4(), 1, "Beam", D("5"), "ea", D("120"), D("600.00"), None, None
            ),
            InvoiceLineFacts(uuid.uuid4(), 2, "Bolts", D("5"), "ea", D("1"), D("5.00"), None, None),
        )
    )
    result = evaluate(inv, po(lines=(l1, l2)), Policy(), [])
    assert [r.mapping for r in result.line_results] == ["unmatched", "unmatched"]
    explicit = replace(inv, lines=(replace(inv.lines[0], purchase_order_line_id=l2.id),))
    result = evaluate(replace(explicit, total_amount=D("600.00")), po(lines=(l1, l2)), Policy(), [])
    assert [r.mapping for r in result.line_results] == ["explicit"]
    assert result.findings == []


def test_fingerprint_stable_for_same_numbers_and_changes_otherwise() -> None:
    a = evaluate(invoice("100"), po(), Policy(), []).findings[0].fingerprint
    b = evaluate(invoice("100"), po(), Policy(), []).findings[0].fingerprint
    c = evaluate(invoice("90"), po(), Policy(), []).findings[0].fingerprint
    assert a == b != c


def test_invoice_number_normalization() -> None:
    assert normalize_invoice_number("INV-2026-1048") == normalize_invoice_number("inv 2026/1048")


def test_evidence_is_reproducible_json() -> None:
    result = evaluate(invoice("100"), po(), Policy(), [])
    assert result.evidence["po"]["lines"][0]["accepted"] == "75"
    assert result.evidence["policy_version"].startswith("matching.v1:")
