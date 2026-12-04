"""Document use cases: upload, visibility, (re)processing and human review."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session

from app.ai.extraction import pipeline
from app.ai.extraction.validation import validate_extraction
from app.ai.schemas.extraction import SCHEMAS
from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.permissions import Permission
from app.core.tenancy import OrgContext
from app.modules.audit.service import record_audit
from app.modules.documents.file_checks import check_pdf, sanitize_filename, sniff_content_type
from app.modules.documents.models import (
    Document,
    DocumentExtraction,
    DocumentType,
    ProcessingStatus,
    ReviewStatus,
    SourceChannel,
)
from app.storage.provider import ObjectStorageProvider
from app.workers import queue
from app.workers.models import Job, JobStatus


class ReviewError(AppError):
    status_code = 422
    code = "review_rejected"


def visible_documents(ctx: OrgContext) -> Select[Document]:
    """Tenant-scoped; users without documents:read only see their own uploads."""
    stmt = select(Document).where(Document.organization_id == ctx.organization_id)
    if not ctx.can(Permission.DOCUMENTS_READ):
        stmt = stmt.where(Document.uploaded_by_user_id == ctx.user_id)
    return stmt


def get_visible(
    db: Session, ctx: OrgContext, document_id: uuid.UUID, *, for_update: bool = False
) -> Document:
    stmt = visible_documents(ctx).where(Document.id == document_id)
    if for_update:
        stmt = stmt.with_for_update()
    doc = db.scalars(stmt).one_or_none()
    if doc is None:
        raise NotFoundError("Document not found")
    return doc


def latest_extraction(db: Session, document_id: uuid.UUID) -> DocumentExtraction | None:
    return db.scalars(
        select(DocumentExtraction)
        .where(DocumentExtraction.document_id == document_id)
        .order_by(DocumentExtraction.extraction_version.desc())
        .limit(1)
    ).one_or_none()


def active_job(db: Session, doc: Document) -> Job | None:
    return db.scalars(
        select(Job)
        .where(
            Job.organization_id == doc.organization_id,
            Job.job_type == pipeline.JOB_TYPE,
            Job.payload_json["document_id"].astext == str(doc.id),
            Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
        )
        .limit(1)
    ).one_or_none()


def _enqueue_extraction(db: Session, doc: Document) -> Job:
    attempt = (
        db.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                Job.organization_id == doc.organization_id,
                Job.job_type == pipeline.JOB_TYPE,
                Job.payload_json["document_id"].astext == str(doc.id),
            )
        )
        or 0
    ) + 1
    settings = get_settings()
    job = queue.enqueue(
        db,
        organization_id=doc.organization_id,
        job_type=pipeline.JOB_TYPE,
        idempotency_key=f"extract:{doc.id}:{attempt}",
        payload={"document_id": str(doc.id)},
        max_attempts=settings.ai_extraction_max_retries + 1,
    )
    doc.processing_status = ProcessingStatus.QUEUED
    doc.last_error_safe = None
    return job


@dataclass(frozen=True)
class UploadResult:
    document: Document
    duplicate: bool


def upload(
    db: Session,
    ctx: OrgContext,
    storage: ObjectStorageProvider,
    *,
    data: bytes,
    filename: str | None,
    document_type: DocumentType,
    process: bool,
) -> UploadResult:
    content_type = sniff_content_type(data)
    if content_type == "application/pdf":
        check_pdf(data)
    checksum = hashlib.sha256(data).hexdigest()

    existing = db.scalars(
        select(Document).where(
            Document.organization_id == ctx.organization_id, Document.checksum_sha256 == checksum
        )
    ).one_or_none()
    if existing is not None:
        record_audit(
            db,
            ctx=ctx,
            action="document.duplicate_upload_detected",
            entity_type="document",
            entity_id=existing.id,
            after={"filename": sanitize_filename(filename)},
        )
        db.commit()
        if not (ctx.can(Permission.DOCUMENTS_READ) or existing.uploaded_by_user_id == ctx.user_id):
            # Do not reveal another user's document (name, id, status) to someone who
            # may only see their own uploads; they already hold the bytes, nothing more.
            raise ConflictError(
                "This file was already uploaded to this organization by someone else. "
                "Ask the office team to attach it."
            )
        return UploadResult(existing, duplicate=True)

    now = datetime.now(UTC)
    key = f"{ctx.organization_id}/{now:%Y}/{now:%m}/{uuid.uuid4().hex}"
    # Write the immutable object first. If the DB commit then fails, an orphan
    # object remains (harmless, unreferenced); the reverse would lose evidence.
    storage.put(key, data)
    doc = Document(
        organization_id=ctx.organization_id,
        document_type=document_type,
        original_filename=sanitize_filename(filename),
        content_type=content_type,
        file_size=len(data),
        storage_provider=storage.name,
        storage_key=key,
        checksum_sha256=checksum,
        uploaded_by_user_id=ctx.user_id,
        source_channel=SourceChannel.WEB_UPLOAD,
        processing_status=ProcessingStatus.UPLOADED,
    )
    db.add(doc)
    db.flush()
    if process:
        _enqueue_extraction(db, doc)
    record_audit(
        db,
        ctx=ctx,
        action="document.uploaded",
        entity_type="document",
        entity_id=doc.id,
        after={
            "document_type": document_type,
            "filename": doc.original_filename,
            "content_type": content_type,
            "file_size": len(data),
            "checksum_sha256": checksum,
        },
    )
    db.commit()
    return UploadResult(doc, duplicate=False)


def is_locked(doc: Document) -> bool:
    """Accepted *and* used: an invoice, quotation or delivery was created from it.

    An accepted document from which nothing was created can still be reviewed again
    or re-processed, so an incomplete acceptance is never a dead end (INV-04)."""
    return doc.processing_status is ProcessingStatus.COMPLETED and doc.related_entity_id is not None


def request_processing(db: Session, ctx: OrgContext, doc: Document) -> Job:
    if is_locked(doc):
        raise ConflictError(
            "This document has already been accepted and used; it cannot be re-processed"
        )
    job = active_job(db, doc)
    if job is not None:
        return job  # idempotent: already queued or running
    job = _enqueue_extraction(db, doc)
    record_audit(
        db,
        ctx=ctx,
        action="document.processing_requested",
        entity_type="document",
        entity_id=doc.id,
    )
    db.commit()
    return job


def review(
    db: Session,
    ctx: OrgContext,
    doc: Document,
    *,
    base_extraction_id: uuid.UUID,
    decision: str,
    data: dict[str, Any] | None,
    reason: str | None,
) -> DocumentExtraction:
    """Human confirmation or correction. Creates a new extraction revision; the
    machine extraction it was based on is kept unchanged (apart from its status)."""
    latest = latest_extraction(db, doc.id)
    if latest is None:
        raise ReviewError("There is no extraction to review yet")
    if latest.id != base_extraction_id:
        raise ConflictError("A newer extraction exists. Reload before reviewing.")
    if is_locked(doc):
        raise ConflictError(
            "This document has already been reviewed and used; correct the "
            f"{doc.related_entity_type or 'record'} created from it instead"
        )
    reopened = doc.processing_status is ProcessingStatus.COMPLETED
    if doc.document_type not in SCHEMAS:
        raise ReviewError("This document type has no extraction schema to review")

    now = datetime.now(UTC)
    if decision == "reject":
        if not (reason and reason.strip()):
            raise ReviewError("A reason is required to reject a document")
        latest.review_status = ReviewStatus.REJECTED
        latest.reviewed_by_user_id, latest.reviewed_at = ctx.user_id, now
        doc.processing_status = ProcessingStatus.FAILED
        doc.last_error_safe = f"Rejected in review: {reason.strip()[:400]}"
        record_audit(
            db,
            ctx=ctx,
            action="document.extraction_rejected",
            entity_type="document",
            entity_id=doc.id,
            reason=reason,
        )
        db.commit()
        return latest

    if data is None:
        raise ReviewError("Reviewed data is required to accept an extraction")
    outcome = validate_extraction(
        DocumentType(doc.document_type),
        {**data, "confidence": {}, "warnings": []},
        source_text=None,
    )
    if outcome.data is None or outcome.schema_errors:
        # A person's input is never silently blanked: every invalid field is refused.
        errors = outcome.schema_errors or outcome.validation_errors
        raise ReviewError(
            "The reviewed data is not valid: " + "; ".join(e["message"] for e in errors[:5]),
            details=errors,
        )
    missing = _missing_for_use(DocumentType(doc.document_type), outcome.data)
    if missing:
        raise ReviewError(
            "Cannot accept: " + "; ".join(missing) + ". Correct the data, or reject the document.",
            details=[{"field": m.split(" ")[0], "message": m} for m in missing],
        )
    if outcome.validation_errors and not (reason and reason.strip()):
        raise ReviewError(
            "Amounts do not reconcile. Correct them, or give a reason to accept the document "
            "as issued by the supplier.",
            details=outcome.validation_errors,
        )

    before_data = latest.extracted_json or {}
    changed = sorted(
        k for k in set(before_data) | set(outcome.data) if before_data.get(k) != outcome.data.get(k)
    )

    db.execute(
        update(DocumentExtraction)
        .where(
            DocumentExtraction.document_id == doc.id,
            DocumentExtraction.review_status.in_(
                # On a re-review, the earlier acceptance is replaced as well.
                [ReviewStatus.PENDING_REVIEW, ReviewStatus.ACCEPTED]
                if reopened
                else [ReviewStatus.PENDING_REVIEW]
            ),
        )
        .values(review_status=ReviewStatus.SUPERSEDED)
    )
    revision = DocumentExtraction(
        organization_id=doc.organization_id,
        document_id=doc.id,
        extraction_version=latest.extraction_version + 1,
        based_on_extraction_id=latest.id,
        provider="human_review",
        model=None,
        schema_version=outcome.schema_version or latest.schema_version,
        extracted_json=outcome.data,
        # Human-entered values are not model guesses; keep the machine scores for
        # unchanged fields and mark corrected ones as 1.0 (confirmed by a person).
        confidence_json={**(latest.confidence_json or {}), **dict.fromkeys(changed, 1.0)},
        validation_errors_json=outcome.validation_errors,
        warnings_json=latest.warnings_json,
        review_reasons_json=[],
        source_text=latest.source_text,
        review_status=ReviewStatus.ACCEPTED,
        reviewed_by_user_id=ctx.user_id,
        reviewed_at=now,
    )
    db.add(revision)
    doc.processing_status = ProcessingStatus.COMPLETED
    doc.last_error_safe = None
    db.flush()
    record_audit(
        db,
        ctx=ctx,
        action="document.extraction_reviewed",
        entity_type="document",
        entity_id=doc.id,
        before={k: before_data.get(k) for k in changed},
        after={
            "corrected_fields": changed,
            **{k: outcome.data.get(k) for k in changed},
            "extraction_version": revision.extraction_version,
            "re_review": reopened,
        },
        reason=reason,
    )
    db.commit()
    return revision


def _missing_for_use(document_type: DocumentType, data: dict[str, Any]) -> list[str]:
    """What an accepted invoice extraction needs to become an invoice (INV-04)."""
    if document_type is not DocumentType.INVOICE:
        return []
    missing = []
    if not data.get("invoice_number"):
        missing.append("invoice_number is required")
    if not data.get("total_amount"):
        missing.append("total_amount is required")
    lines = data.get("line_items") or []
    if not lines:
        missing.append("line_items is required (at least one line)")
    for i, line in enumerate(lines):
        for key in ("quantity", "unit_price"):
            if line.get(key) in (None, ""):
                missing.append(f"line_items.{i}.{key} is required")
    return missing
