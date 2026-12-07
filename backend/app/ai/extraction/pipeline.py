"""Document extraction job.

Transaction discipline (CLAUDE.md §10.1): the database transaction is closed
before the AI provider is called and a new one is opened to persist the result.
A provider failure never loses or alters the stored document.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.ai.extraction.text import IMAGE_TYPES, extract_text
from app.ai.extraction.validation import (
    DEFAULT_CRITICAL_THRESHOLD,
    DEFAULT_ROUNDING_TOLERANCE,
    ValidationOutcome,
    validate_extraction,
)
from app.ai.providers.base import (
    ExtractionRequest,
    LLMProvider,
    ProviderError,
    ProviderResult,
    ProviderTransientError,
)
from app.ai.providers.mock import RulesExtractor
from app.ai.schemas.extraction import SCHEMAS
from app.core.config import get_settings
from app.modules.audit.models import ActorType
from app.modules.audit.service import record_audit
from app.modules.documents.models import (
    Document,
    DocumentExtraction,
    DocumentType,
    ProcessingStatus,
    ReviewStatus,
)
from app.modules.organizations.models import Organization
from app.storage.provider import ObjectStorageProvider
from app.workers.models import Job

logger = logging.getLogger(__name__)

JOB_TYPE = "document.extract"

SessionScope = Callable[[], AbstractContextManager[Session]]


class JobError(Exception):
    def __init__(self, safe_message: str, *, retryable: bool) -> None:
        super().__init__(safe_message)
        self.safe_message = safe_message
        self.retryable = retryable


@dataclass(frozen=True)
class _Loaded:
    organization_id: uuid.UUID
    document_type: str
    content_type: str
    storage_key: str
    critical_threshold: float
    rounding_tolerance: Decimal
    ai_calls_today: int


def _thresholds(org: Organization) -> tuple[float, Decimal]:
    """Per-organization overrides (settings_json.extraction), else defaults."""
    cfg = (org.settings_json or {}).get("extraction", {})
    threshold = float(cfg.get("critical_threshold", DEFAULT_CRITICAL_THRESHOLD))
    tolerance = Decimal(str(cfg.get("rounding_tolerance", DEFAULT_ROUNDING_TOLERANCE)))
    return threshold, tolerance


# Review reasons that a paid AI call cannot fix: skip the call for these.
_NOT_AI_FIXABLE = (
    "Possible prompt-injection text in document",
    "Extractor reported suspicious instructions in document",
)


def ai_calls_today(db: Session, organization_id: uuid.UUID) -> int:
    """Paid AI calls today for the shared daily cap: extraction plus AI suggestions."""
    from app.modules.ai_assist.features import suggestion_calls_today

    return extraction_calls_today(db, organization_id) + suggestion_calls_today(db, organization_id)


def extraction_calls_today(db: Session, organization_id: uuid.UUID) -> int:
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(
        db.scalar(
            select(func.count())
            .select_from(DocumentExtraction)
            .where(
                DocumentExtraction.organization_id == organization_id,
                DocumentExtraction.provider.notin_(("mock", "rules", "human_review", "none")),
                DocumentExtraction.created_at >= start,
            )
        )
        or 0
    )


def _call(provider: LLMProvider, request: ExtractionRequest) -> ProviderResult:
    try:
        return provider.extract(request)
    except ProviderError as exc:
        raise JobError(exc.safe_message, retryable=isinstance(exc, ProviderTransientError)) from exc


def _extract_tiered(
    provider: LLMProvider,
    doc_type: DocumentType,
    text: str | None,
    image: bytes | None,
    content_type: str,
    *,
    is_image: bool,
    ai_calls_today: int,
) -> tuple[ProviderResult | None, list[str]]:
    """Cheapest path first (cost control requested for this deployment):

    1. Mock provider (dev/tests): use it directly.
    2. Rule-based extractor (free). If its result needs no review for reasons an
       AI could fix, use it and make no AI call.
    3. Paid AI provider, only within the per-organization daily limit.
    """
    if doc_type not in SCHEMAS:
        return None, ["No extraction schema for this document type"]
    settings = get_settings()
    if provider.name == "mock":
        if not text:
            return None, [
                "No text layer found (scanned or image document) and no OCR provider is configured"
            ]
        return _call(provider, ExtractionRequest(doc_type, text)), []

    rules_result: ProviderResult | None = None
    if text:
        rules_result = RulesExtractor().extract(ExtractionRequest(doc_type, text))
        rules_outcome = validate_extraction(doc_type, rules_result.raw, source_text=text)
        if not [r for r in rules_outcome.review_reasons if r not in _NOT_AI_FIXABLE]:
            return rules_result, []
    elif is_image and not settings.openai_image_extraction:
        return None, [
            "Image extraction by AI is disabled (OPENAI_IMAGE_EXTRACTION); enter manually"
        ]
    elif not is_image:
        return None, ["No text layer found (scanned document) and no OCR provider is configured"]

    if ai_calls_today >= settings.ai_daily_call_limit_per_org:
        note = "Daily AI extraction limit reached; using the rule-based result for manual review"
        return rules_result, [note]

    request = ExtractionRequest(
        doc_type,
        text,
        image_bytes=image if is_image else None,
        image_content_type=content_type if is_image else None,
    )
    return _call(provider, request), []


def run_extraction(
    job: Job, session_scope: SessionScope, storage: ObjectStorageProvider, provider: LLMProvider
) -> None:
    document_id = uuid.UUID(str(job.payload_json["document_id"]))

    # --- Transaction 1: load and mark processing (tenant re-validated from the job) ---
    with session_scope() as db:
        doc = db.scalars(
            select(Document).where(
                Document.id == document_id, Document.organization_id == job.organization_id
            )
        ).one_or_none()
        if doc is None:
            raise JobError("Document not found for this organization", retryable=False)
        org = db.get_one(Organization, doc.organization_id)
        threshold, tolerance = _thresholds(org)
        loaded = _Loaded(
            doc.organization_id,
            doc.document_type,
            doc.content_type,
            doc.storage_key,
            threshold,
            tolerance,
            ai_calls_today(db, doc.organization_id),
        )
        doc.processing_status = ProcessingStatus.PROCESSING
        doc.last_error_safe = None
        db.commit()

    # --- No transaction open: storage read, text extraction, AI call ---
    settings = get_settings()
    data = storage.get(loaded.storage_key)
    doc_text = extract_text(data, loaded.content_type, settings.extraction_max_text_chars)
    doc_type = DocumentType(loaded.document_type)
    is_image = loaded.content_type in IMAGE_TYPES

    result, pre_warnings = _extract_tiered(
        provider,
        doc_type,
        doc_text.text,
        data if is_image else None,
        loaded.content_type,
        is_image=is_image,
        ai_calls_today=loaded.ai_calls_today,
    )
    if doc_text.truncated:
        pre_warnings.append("Document text was truncated before extraction")

    if result is not None:
        outcome = validate_extraction(
            doc_type,
            result.raw,
            source_text=doc_text.text,
            critical_threshold=loaded.critical_threshold,
            rounding_tolerance=loaded.rounding_tolerance,
        )
    else:
        # Nothing could be sent to an extractor: record why and route to manual review.
        outcome = ValidationOutcome(
            data=None,
            schema_version=SCHEMAS[doc_type][1] if doc_type in SCHEMAS else None,
            review_reasons=list(pre_warnings),
        )
    outcome.warnings = [*pre_warnings, *outcome.warnings]

    # --- Transaction 2: persist the extraction revision and new status ---
    with session_scope() as db:
        doc = db.scalars(
            select(Document)
            .where(Document.id == document_id, Document.organization_id == loaded.organization_id)
            .with_for_update()
        ).one()
        version = (
            db.scalar(
                select(func.max(DocumentExtraction.extraction_version)).where(
                    DocumentExtraction.document_id == doc.id
                )
            )
            or 0
        ) + 1
        db.execute(
            update(DocumentExtraction)
            .where(
                DocumentExtraction.document_id == doc.id,
                DocumentExtraction.review_status == ReviewStatus.PENDING_REVIEW,
            )
            .values(review_status=ReviewStatus.SUPERSEDED)
        )
        extraction = DocumentExtraction(
            organization_id=doc.organization_id,
            document_id=doc.id,
            extraction_version=version,
            provider=result.provider if result else "none",
            model=result.model if result else None,
            schema_version=outcome.schema_version or "none",
            extracted_json=outcome.data,
            confidence_json=outcome.confidence,
            validation_errors_json=outcome.validation_errors,
            warnings_json=outcome.warnings,
            review_reasons_json=outcome.review_reasons,
            source_text=doc_text.text,
            token_usage_json=result.usage if result else {},
        )
        db.add(extraction)
        doc.processing_status = (
            ProcessingStatus.NEEDS_REVIEW if outcome.needs_review else ProcessingStatus.EXTRACTED
        )
        db.flush()
        record_audit(
            db,
            action="document.extracted",
            entity_type="document",
            entity_id=doc.id,
            organization_id=doc.organization_id,
            actor_type=ActorType.SYSTEM,
            after={
                "extraction_version": version,
                "provider": extraction.provider,
                "model": extraction.model,
                "status": doc.processing_status,
                "review_reasons": outcome.review_reasons,
            },
        )
        db.commit()


def on_extraction_failure(
    job: Job, session_scope: SessionScope, error: JobError, will_retry: bool
) -> None:
    """Keep the document visible with a safe error; it is never deleted."""
    with session_scope() as db:
        doc = db.scalars(
            select(Document).where(
                Document.id == uuid.UUID(str(job.payload_json["document_id"])),
                Document.organization_id == job.organization_id,
            )
        ).one_or_none()
        if doc is None:
            return
        doc.processing_status = ProcessingStatus.QUEUED if will_retry else ProcessingStatus.FAILED
        doc.last_error_safe = (
            f"{error.safe_message}. Retrying automatically." if will_retry else error.safe_message
        )
        if not will_retry:
            record_audit(
                db,
                action="document.extraction_failed",
                entity_type="document",
                entity_id=doc.id,
                organization_id=doc.organization_id,
                actor_type=ActorType.SYSTEM,
                after={"error": error.safe_message},
            )
        db.commit()
