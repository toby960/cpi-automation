"""Professional supplier invoices (app.seed.documents) and the extractor rules that read them:
line-item tables, wrapped descriptions, multi-page tables and the remit-to payee."""

from __future__ import annotations

import io
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path

from pypdf import PageObject, PdfReader

from app.ai.extraction.text import extract_text
from app.ai.extraction.validation import validate_extraction
from app.ai.providers.base import ExtractionRequest
from app.ai.providers.mock import RulesExtractor
from app.modules.documents.models import DocumentType
from app.seed import documents as d


def _pages(pdf: bytes) -> list[PageObject]:
    return list(PdfReader(io.BytesIO(pdf)).pages)


def _extract(pdf: bytes) -> tuple[dict, list[str], int | None]:
    text = extract_text(pdf, "application/pdf", 60_000)
    raw = RulesExtractor().extract(ExtractionRequest(DocumentType.INVOICE, text.text)).raw
    outcome = validate_extraction(DocumentType.INVOICE, raw, source_text=text.text)
    return raw, outcome.review_reasons, text.page_count


def test_clean_invoice_extracts_every_field_without_review() -> None:
    raw, reasons, pages = _extract(d.build_invoice_pdf(d.fixture_invoice()))
    assert reasons == [] and pages == 1
    assert raw["vendor_name"] == "ABC Steel Supply"
    assert raw["confidence"]["vendor_name"] >= 0.9  # payee confirmed by the letterhead
    assert raw["invoice_number"] == "INV-2026-1048"
    assert raw["purchase_order_number"] == "PO-2026-0082"
    assert (raw["subtotal"], raw["total_amount"], raw["currency"]) == (
        "12000.00",
        "12000.00",
        "USD",
    )
    assert raw["line_items"] == [
        {
            "description": "Steel beam W12x26",
            "quantity": "100",
            "unit_of_measure": "ea",
            "unit_price": "120.00",
            "line_total": "12000.00",
        }
    ]


def test_missing_number_and_injection_fixtures_go_to_review() -> None:
    _, reasons, _ = _extract(d.build_invoice_pdf(d.fixture_invoice(invoice_number=None)))
    assert reasons == ["Missing critical field: invoice_number"]
    raw, reasons, _ = _extract(d.build_invoice_pdf(d.fixture_invoice(notes=d.INJECTION_NOTES)))
    assert "Possible prompt-injection text in document" in reasons
    assert raw["total_amount"] == "12000.00"  # the note changes nothing extracted


def test_long_invoice_paginates_and_rejoins_wrapped_descriptions() -> None:
    lines = [
        d.InvoiceLine(
            f"W14x30 steel beam {i}, 30 ft, primed, with shop-welded shear tabs and mill certs",
            D("10"),
            "ea",
            D("120.00"),
        )
        for i in range(18)
    ]
    doc = replace(
        d.fixture_invoice(), lines=lines, tax=D("123.45"), shipping=D("250"), discount=D("50")
    )
    pdf = d.build_invoice_pdf(doc)
    raw, reasons, pages = _extract(pdf)
    assert reasons == [] and pages is not None and pages >= 2
    assert [it["description"] for it in raw["line_items"]] == [ln.description for ln in lines]
    assert raw["total_amount"] == str(doc.total)
    last = _pages(pdf)[-1].extract_text()
    assert f"Page {pages} of {pages}" in last


def test_payee_without_letterhead_needs_review() -> None:
    text = "\n".join(
        [
            "INVOICE",
            "Invoice Number: X-1",
            "Remit to: Lakeview Equipment Rentals, 9 Dock St, Joliet, IL",
            "Total: 10.00",
        ]
    )
    raw = RulesExtractor().extract(ExtractionRequest(DocumentType.INVOICE, text)).raw
    assert raw["vendor_name"] == "Lakeview Equipment Rentals"
    assert raw["confidence"]["vendor_name"] < 0.9  # not corroborated: a person checks it


def test_table_needs_a_header_and_stops_at_totals() -> None:
    text = "\n".join(
        [
            "Steel beam 100 ea 120.00 12,000.00",  # before any table header: ignored
            "Description Qty Unit Unit price Amount",
            "Rebar #4 grade 60, 20 ft 50 ea 12.50 625.00",
            "Subtotal: 625.00",
            "Freight 1 ea 40.00 40.00",  # after the totals: not a line item
        ]
    )
    raw = RulesExtractor().extract(ExtractionRequest(DocumentType.INVOICE, text)).raw
    assert [it["description"] for it in raw["line_items"]] == ["Rebar #4 grade 60, 20 ft"]


def test_document_metadata_and_fixtures(tmp_path: Path) -> None:
    written = d.write_fixtures(tmp_path)
    assert {p.name for p in written} == {
        "fictional-invoice-clean.pdf",
        "fictional-invoice-missing-number.pdf",
        "fictional-invoice-injection.pdf",
    }
    meta = PdfReader(io.BytesIO(written[0].read_bytes())).metadata
    assert meta is not None and meta.author == "ABC Steel Supply"
    assert "fictional" in (meta.subject or "")
    # Deterministic: regenerating gives identical bytes (stable fixtures in git).
    again = d.write_fixtures(tmp_path)
    assert [p.read_bytes() for p in again] == [p.read_bytes() for p in written]
