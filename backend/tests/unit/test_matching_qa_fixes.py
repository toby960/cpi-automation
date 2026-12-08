"""Regression tests for QA findings on the matching engine (the QA_INVOICES QA review)."""

from __future__ import annotations

from dataclasses import replace

from app.modules.matching.engine import (
    Policy,
    evaluate,
    normalize_invoice_number,
    normalize_unit,
)
from tests.unit.test_matching_engine import invoice, po, types


def test_inv05_closed_po_is_not_valid_for_billing() -> None:
    result = evaluate(invoice(qty="10"), po(accepted="100", status="closed"), Policy(), [])
    assert "po_invalid" in types(result)


def test_inv13_price_tolerance_compares_unrounded_percentage() -> None:
    # +2.004% rounds to 2.00% but exceeds a 2% tolerance.
    over = evaluate(
        invoice(qty="10", price="1020.04"), po(accepted="10", price="1000.00"), Policy(), []
    )
    assert "price_variance" in types(over)
    exact = evaluate(
        invoice(qty="10", price="1020.00"), po(accepted="10", price="1000.00"), Policy(), []
    )
    assert "price_variance" not in types(exact)


def test_inv18_leading_zeros_do_not_hide_duplicates() -> None:
    assert normalize_invoice_number("INV-D-01") == normalize_invoice_number("INV-D-1")
    assert normalize_invoice_number("INV-2026-1048") == normalize_invoice_number("inv 2026/1048")
    assert normalize_invoice_number("A-10") != normalize_invoice_number("A-1")
    assert normalize_invoice_number("0") == "0"


def test_inv19_inactive_vendor_is_a_finding() -> None:
    result = evaluate(invoice(vendor_status="suspended"), po(), Policy(), [])
    assert "vendor_inactive" in types(result)
    assert "vendor_inactive" not in types(
        evaluate(invoice(vendor_status="active"), po(), Policy(), [])
    )


def test_inv20_unit_synonyms_are_normalised() -> None:
    assert normalize_unit("each") == normalize_unit("EA") == "ea"
    assert normalize_unit("Feet") == "ft"
    assert normalize_unit("box") != normalize_unit("ea")
    each = (replace(invoice().lines[0], unit_of_measure="each"),)
    assert "uom_mismatch" not in types(evaluate(invoice(lines=each), po(), Policy(), []))
    box = (replace(invoice().lines[0], unit_of_measure="box"),)
    assert "uom_mismatch" in types(evaluate(invoice(lines=box), po(), Policy(), []))
