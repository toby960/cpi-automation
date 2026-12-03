"""AI usage is minimised: rules first, AI only when it can help, capped per org per day."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai.extraction.pipeline import SessionScope
from app.ai.providers.base import ExtractionRequest, ProviderResult
from app.ai.providers.mock import MockLLMProvider
from app.core.config import get_settings
from app.core.permissions import Role
from app.workers.runner import run_once
from tests.factories import login, make_member, make_org
from tests.pdf_builder import CLEAN_INVOICE, INJECTION_INVOICE, TINY_PNG, build_pdf

pytestmark = pytest.mark.db
API = "/api/v1"


class CountingAI:
    """Stands in for a paid provider; answers like a good model would."""

    name = "openai"

    def __init__(self) -> None:
        self.calls = 0

    def extract(self, request: ExtractionRequest) -> ProviderResult:
        self.calls += 1
        raw = (
            MockLLMProvider()
            .extract(ExtractionRequest(request.document_type, request.text or ""))
            .raw
        )
        raw["invoice_number"] = raw["invoice_number"] or "INV-FROM-AI"
        raw["confidence"]["invoice_number"] = 0.95
        return ProviderResult(provider="openai", model="fake-paid-model", raw=raw)


@pytest.fixture
def client(api: TestClient, db: Session) -> TestClient:
    return login(api, make_member(db, make_org(db, "Cost test"), Role.AP_SPECIALIST))


def process(
    client: TestClient, scope: SessionScope, ai: CountingAI, data: bytes, name: str = "i.pdf"
) -> dict[str, Any]:
    doc = client.post(
        f"{API}/documents",
        files={"file": (name, data, "application/pdf")},
        data={"document_type": "invoice"},
    ).json()["document"]
    run_once(scope, provider=ai)
    result: dict[str, Any] = client.get(f"{API}/documents/{doc['id']}").json()
    return result


def test_clean_document_uses_rules_and_no_ai(
    client: TestClient, worker_scope: SessionScope
) -> None:
    ai = CountingAI()
    detail = process(client, worker_scope, ai, build_pdf(CLEAN_INVOICE))
    assert ai.calls == 0
    assert detail["latest_extraction"]["provider"] == "rules"
    assert detail["processing_status"] == "extracted"


def test_ai_called_only_when_rules_are_insufficient(
    client: TestClient, worker_scope: SessionScope
) -> None:
    ai = CountingAI()
    lines = [ln for ln in CLEAN_INVOICE if not ln.startswith("Invoice Number")]
    detail = process(client, worker_scope, ai, build_pdf(lines))
    assert ai.calls == 1
    assert detail["latest_extraction"]["provider"] == "openai"
    assert detail["latest_extraction"]["extracted_json"]["invoice_number"] == "INV-FROM-AI"


def test_injection_alone_does_not_trigger_ai(
    client: TestClient, worker_scope: SessionScope
) -> None:
    ai = CountingAI()
    detail = process(client, worker_scope, ai, build_pdf(INJECTION_INVOICE))
    assert ai.calls == 0
    assert detail["processing_status"] == "needs_review"


def test_daily_limit_stops_ai_calls(
    client: TestClient, worker_scope: SessionScope, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "ai_daily_call_limit_per_org", 1)
    ai = CountingAI()
    missing = [ln for ln in CLEAN_INVOICE if not ln.startswith("Invoice Number")]
    process(client, worker_scope, ai, build_pdf([*missing, "Ref: a"]))
    second = process(client, worker_scope, ai, build_pdf([*missing, "Ref: b"]))
    assert ai.calls == 1
    assert second["processing_status"] == "needs_review"
    assert second["latest_extraction"]["provider"] == "rules"
    assert any(
        "Daily AI extraction limit" in w for w in second["latest_extraction"]["warnings_json"]
    )


def test_images_skip_ai_unless_enabled(
    client: TestClient, worker_scope: SessionScope, monkeypatch: pytest.MonkeyPatch
) -> None:
    ai = CountingAI()
    detail = process(client, worker_scope, ai, TINY_PNG, name="photo.png")
    assert ai.calls == 0
    assert any("disabled" in r for r in detail["latest_extraction"]["review_reasons_json"])
