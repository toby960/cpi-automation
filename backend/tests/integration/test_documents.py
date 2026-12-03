from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.extraction.pipeline import SessionScope
from app.ai.providers.base import (
    ExtractionRequest,
    ProviderPermanentError,
    ProviderResult,
    ProviderTransientError,
)
from app.ai.providers.mock import MockLLMProvider
from app.core.config import get_settings
from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.documents.models import Document
from app.modules.organizations.models import Organization
from app.modules.users.models import User
from app.workers.models import Job, JobStatus
from app.workers.runner import run_once
from tests.factories import login, make_member, make_org
from tests.pdf_builder import CLEAN_INVOICE, INJECTION_INVOICE, TINY_PNG, build_pdf

pytestmark = pytest.mark.db
API = "/api/v1"


@pytest.fixture
def org(db: Session) -> Organization:
    return make_org(db, "ABC (test)")


@pytest.fixture
def ap(db: Session, org: Organization) -> User:
    return make_member(db, org, Role.AP_SPECIALIST)


@pytest.fixture
def as_ap(api: TestClient, ap: User) -> TestClient:
    return login(api, ap)


def upload(
    client: TestClient,
    data: bytes,
    name: str = "inv.pdf",
    doc_type: str = "invoice",
    process: bool = True,
) -> Any:
    return client.post(
        f"{API}/documents",
        files={"file": (name, data, "application/octet-stream")},
        data={"document_type": doc_type, "process": str(process).lower()},
    )


def run_worker(scope: SessionScope, provider: Any = None) -> Job | None:
    return run_once(scope, provider=provider or MockLLMProvider())


# --- Upload, immutability, download ---------------------------------------------------------


def test_upload_extract_and_download_original(
    as_ap: TestClient, worker_scope: SessionScope, db: Session
) -> None:
    pdf = build_pdf(CLEAN_INVOICE)
    created = upload(as_ap, pdf, name="../../INV 1048.pdf")
    assert created.status_code == 201, created.text
    doc = created.json()["document"]
    assert doc["processing_status"] == "queued"
    assert doc["original_filename"] == "INV 1048.pdf"
    assert doc["content_type"] == "application/pdf"

    job = run_worker(worker_scope)
    assert job is not None and job.status == JobStatus.SUCCEEDED

    detail = as_ap.get(f"{API}/documents/{doc['id']}").json()
    assert detail["processing_status"] == "extracted"
    ext = detail["latest_extraction"]
    assert ext["extraction_version"] == 1 and ext["provider"] == "mock"
    assert ext["schema_version"] == "invoice.v1"
    assert ext["extracted_json"]["invoice_number"] == "INV-2026-1048"
    assert ext["review_reasons_json"] == []

    content = as_ap.get(f"{API}/documents/{doc['id']}/content")
    assert content.content == pdf  # byte-identical original
    assert content.headers["x-content-type-options"] == "nosniff"
    assert content.headers["content-security-policy"].startswith("sandbox")
    assert content.headers["cache-control"] == "private, no-store"

    actions = db.scalars(select(AuditLog.action).where(AuditLog.entity_id == doc["id"])).all()
    assert {"document.uploaded", "document.extracted"} <= set(actions)


def test_duplicate_file_returns_existing_document(as_ap: TestClient, db: Session) -> None:
    pdf = build_pdf(CLEAN_INVOICE)
    first = upload(as_ap, pdf).json()["document"]
    second = upload(as_ap, pdf, name="copy.pdf")
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["document"]["id"] == first["id"]
    assert as_ap.get(f"{API}/documents").json()["total"] == 1
    assert (
        db.scalar(
            select(AuditLog.id).where(AuditLog.action == "document.duplicate_upload_detected")
        )
        is not None
    )


@pytest.mark.parametrize(
    ("data", "status", "code"),
    [
        (b"MZ\x90\x00 not really a pdf", 415, "unsupported_media_type"),
        (build_pdf(["x"], javascript="app.alert(1)"), 422, "unsafe_file"),
        (b"%PDF-1.4 truncated", 422, "unsafe_file"),
    ],
)
def test_unsafe_uploads_rejected(as_ap: TestClient, data: bytes, status: int, code: str) -> None:
    response = upload(as_ap, data)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


def test_oversized_upload_rejected(as_ap: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "document_max_upload_mb", 1)
    response = upload(as_ap, b"%PDF-" + b"0" * (1024 * 1024 + 10))
    assert response.status_code == 413


def test_invalid_document_type_rejected(as_ap: TestClient) -> None:
    assert upload(as_ap, build_pdf(["x"]), doc_type="payroll").status_code == 422


# --- Review routing -------------------------------------------------------------------------


def _extract(
    client: TestClient,
    scope: SessionScope,
    lines_or_bytes: list[str] | bytes,
    provider: Any = None,
    **kwargs: Any,
) -> dict[str, Any]:
    data = build_pdf(lines_or_bytes) if isinstance(lines_or_bytes, list) else lines_or_bytes
    doc = upload(client, data, **kwargs).json()["document"]
    run_worker(scope, provider)
    detail: dict[str, Any] = client.get(f"{API}/documents/{doc['id']}").json()
    return detail


def test_amount_mismatch_goes_to_review(as_ap: TestClient, worker_scope: SessionScope) -> None:
    lines = [ln if not ln.startswith("Total") else "Total: 12500.00" for ln in CLEAN_INVOICE]
    detail = _extract(as_ap, worker_scope, lines)
    assert detail["processing_status"] == "needs_review"
    assert "Amounts do not reconcile" in detail["latest_extraction"]["review_reasons_json"]


def test_image_without_ocr_goes_to_review(as_ap: TestClient, worker_scope: SessionScope) -> None:
    detail = _extract(as_ap, worker_scope, TINY_PNG, name="ticket.png")
    assert detail["content_type"] == "image/png"
    assert detail["processing_status"] == "needs_review"
    assert detail["latest_extraction"]["extracted_json"] is None
    assert any("OCR" in r for r in detail["latest_extraction"]["review_reasons_json"])


def test_scenario_10_malicious_instructions_change_nothing(
    as_ap: TestClient, worker_scope: SessionScope, db: Session
) -> None:
    detail = _extract(as_ap, worker_scope, INJECTION_INVOICE)
    assert detail["processing_status"] == "needs_review"
    ext = detail["latest_extraction"]
    assert "Possible prompt-injection text in document" in ext["review_reasons_json"]
    assert ext["extracted_json"]["total_amount"] == "12000.00"
    assert ext["review_status"] == "pending_review"
    # Only upload + extraction happened: no approval, status or bank change of any kind.
    actions = set(db.scalars(select(AuditLog.action).where(AuditLog.entity_id == detail["id"])))
    assert actions == {"document.uploaded", "document.extracted"}


# --- AI failure and retry -----------------------------------------------------------------------


# Missing invoice number: the free rules tier cannot complete it, so the
# (simulated paid) provider is really called.
NEEDS_AI = [ln for ln in CLEAN_INVOICE if not ln.startswith("Invoice Number")]


class FlakyProvider:
    name = "flaky"

    def __init__(self, error: Exception | None) -> None:
        self.error = error

    def extract(self, request: ExtractionRequest) -> ProviderResult:
        if self.error:
            raise self.error
        return MockLLMProvider().extract(request)


def test_transient_failure_retries_then_succeeds(
    as_ap: TestClient, worker_scope: SessionScope, db: Session
) -> None:
    doc = upload(as_ap, build_pdf(NEEDS_AI)).json()["document"]
    job = run_worker(worker_scope, FlakyProvider(ProviderTransientError("AI provider timed out")))
    assert job is not None and job.status == JobStatus.QUEUED and job.attempts == 1
    detail = as_ap.get(f"{API}/documents/{doc['id']}").json()
    assert detail["processing_status"] == "queued"
    assert "Retrying automatically" in detail["last_error_safe"]
    assert detail["active_job"]["attempts"] == 1

    # Not due yet: the worker leaves it alone.
    assert run_worker(worker_scope) is None
    stored = db.get_one(Job, job.id)
    stored.run_after = datetime.now(UTC) - timedelta(seconds=1)
    db.flush()
    job = run_worker(worker_scope, FlakyProvider(None))
    assert job is not None and job.status == JobStatus.SUCCEEDED and job.attempts == 2
    detail = as_ap.get(f"{API}/documents/{doc['id']}").json()
    assert detail["processing_status"] == "needs_review"  # the provider ran; number still absent
    assert detail["latest_extraction"]["provider"] == "mock"


def test_permanent_failure_keeps_document_and_allows_retry(
    as_ap: TestClient, worker_scope: SessionScope
) -> None:
    pdf = build_pdf(NEEDS_AI)
    doc = upload(as_ap, pdf).json()["document"]
    job = run_worker(worker_scope, FlakyProvider(ProviderPermanentError("AI provider rejected")))
    assert job is not None and job.status == JobStatus.FAILED
    detail = as_ap.get(f"{API}/documents/{doc['id']}").json()
    assert detail["processing_status"] == "failed"
    assert detail["last_error_safe"] == "AI provider rejected"
    assert as_ap.get(f"{API}/documents/{doc['id']}/content").content == pdf  # nothing lost

    retry = as_ap.post(f"{API}/documents/{doc['id']}/process")
    assert retry.status_code == 202
    again = as_ap.post(f"{API}/documents/{doc['id']}/process")
    assert again.json()["id"] == retry.json()["id"]  # idempotent while queued
    run_worker(worker_scope, FlakyProvider(None))
    assert as_ap.get(f"{API}/documents/{doc['id']}").json()["processing_status"] == "needs_review"


# --- Human review ---------------------------------------------------------------------------


def test_review_accept_with_correction_creates_new_revision(
    as_ap: TestClient, worker_scope: SessionScope, db: Session
) -> None:
    lines = [ln for ln in CLEAN_INVOICE if not ln.startswith("Invoice Number")]
    detail = _extract(as_ap, worker_scope, lines)
    base = detail["latest_extraction"]
    assert detail["processing_status"] == "needs_review"

    corrected = {**base["extracted_json"], "invoice_number": "INV-2026-1048"}
    response = as_ap.post(
        f"{API}/documents/{detail['id']}/review",
        json={
            "base_extraction_id": base["id"],
            "decision": "accept",
            "data": corrected,
        },
    )
    assert response.status_code == 200, response.text
    after = response.json()
    assert after["processing_status"] == "completed"
    rev = after["latest_extraction"]
    assert (rev["extraction_version"], rev["provider"], rev["review_status"]) == (
        2,
        "human_review",
        "accepted",
    )
    assert rev["based_on_extraction_id"] == base["id"]
    assert rev["confidence_json"]["invoice_number"] == 1.0

    history = as_ap.get(f"{API}/documents/{detail['id']}/extractions").json()
    assert [(h["extraction_version"], h["review_status"]) for h in history] == [
        (2, "accepted"),
        (1, "superseded"),
    ]
    assert history[1]["extracted_json"]["invoice_number"] is None  # original kept as-is

    audit = db.scalars(
        select(AuditLog).where(AuditLog.action == "document.extraction_reviewed")
    ).one()
    assert audit.after_json["corrected_fields"] == ["invoice_number"]
    assert audit.before_json == {"invoice_number": None}

    stale = as_ap.post(
        f"{API}/documents/{detail['id']}/review",
        json={"base_extraction_id": base["id"], "decision": "accept", "data": corrected},
    )
    assert stale.status_code == 409


def test_review_rules(as_ap: TestClient, worker_scope: SessionScope) -> None:
    detail = _extract(as_ap, worker_scope, CLEAN_INVOICE)
    base = detail["latest_extraction"]
    url = f"{API}/documents/{detail['id']}/review"

    bad_schema = as_ap.post(
        url,
        json={
            "base_extraction_id": base["id"],
            "decision": "accept",
            "data": {**base["extracted_json"], "total_amount": 1.5},
        },
    )
    assert bad_schema.status_code == 422

    mismatched = {**base["extracted_json"], "total_amount": "99.00"}
    no_reason = as_ap.post(
        url, json={"base_extraction_id": base["id"], "decision": "accept", "data": mismatched}
    )
    assert no_reason.status_code == 422 and "reconcile" in no_reason.json()["error"]["message"]

    reject_no_reason = as_ap.post(
        url, json={"base_extraction_id": base["id"], "decision": "reject"}
    )
    assert reject_no_reason.status_code == 422
    rejected = as_ap.post(
        url,
        json={
            "base_extraction_id": base["id"],
            "decision": "reject",
            "reason": "Not an invoice (fictional test)",
        },
    )
    assert rejected.json()["processing_status"] == "failed"


# --- Visibility and permissions -------------------------------------------------------------


def test_site_supervisor_sees_only_own_uploads_and_cannot_review(
    api: TestClient, db: Session, org: Organization, ap: User, worker_scope: SessionScope
) -> None:
    login(api, ap)
    ap_doc = upload(api, build_pdf(CLEAN_INVOICE)).json()["document"]
    api.post(f"{API}/auth/logout")

    site = make_member(db, org, Role.SITE_SUPERVISOR)
    login(api, site)
    own = upload(
        api, build_pdf(["Delivery ticket", "Vendor: ABC Steel Supply"]), doc_type="delivery_ticket"
    ).json()["document"]
    listed = [d["id"] for d in api.get(f"{API}/documents").json()["items"]]
    assert listed == [own["id"]]
    assert api.get(f"{API}/documents/{ap_doc['id']}").status_code == 404
    assert api.get(f"{API}/documents/{ap_doc['id']}/content").status_code == 404
    assert api.post(f"{API}/documents/{own['id']}/process").status_code == 403


def test_auditor_reads_but_cannot_upload(api: TestClient, db: Session, org: Organization) -> None:
    login(api, make_member(db, org, Role.AUDITOR))
    assert api.get(f"{API}/documents").status_code == 200
    assert upload(api, build_pdf(["x"])).status_code == 403


def test_upload_rate_limit(as_ap: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.documents import router

    monkeypatch.setattr(router.upload_limiter, "limit", 2)
    assert upload(as_ap, build_pdf(["a"])).status_code == 201
    assert upload(as_ap, build_pdf(["b"])).status_code == 201
    assert upload(as_ap, build_pdf(["c"])).status_code == 429


def test_document_rows_store_no_file_bytes(as_ap: TestClient, db: Session) -> None:
    doc_id = upload(as_ap, build_pdf(CLEAN_INVOICE)).json()["document"]["id"]
    doc = db.get_one(Document, doc_id)
    assert len(doc.storage_key) < 200 and doc.checksum_sha256 and doc.file_size > 0


def test_duplicate_upload_does_not_reveal_another_users_document(
    api: TestClient, db: Session
) -> None:
    from app.core.permissions import Role
    from tests.factories import login, make_member, make_org

    org = make_org(db, "Dup org")
    ap = make_member(db, org, Role.AP_SPECIALIST)
    site = make_member(db, org, Role.SITE_SUPERVISOR)
    pdf = build_pdf(["INVOICE", "Invoice Number: DUP-SECRET-1"])
    login(api, ap)
    first = api.post(
        f"{API}/documents",
        files={"file": ("secret-name.pdf", pdf, "application/pdf")},
        data={"document_type": "invoice", "process": "false"},
    )
    assert first.status_code == 201
    api.cookies.clear()
    login(api, site)
    again = api.post(
        f"{API}/documents",
        files={"file": ("mine.pdf", pdf, "application/pdf")},
        data={"document_type": "delivery_ticket", "process": "false"},
    )
    assert again.status_code == 409
    assert "secret-name" not in again.text and first.json()["document"]["id"] not in again.text
