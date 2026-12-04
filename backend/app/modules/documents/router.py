from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from pydantic import BaseModel, StringConstraints
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crud import escape_like
from app.core.database import get_db
from app.core.pagination import Page, PageParams, apply_sort, page_params, paginate
from app.core.permissions import Permission
from app.core.schemas import RequestModel, ResponseModel
from app.core.tenancy import OrgContext
from app.modules.auth.dependencies import require
from app.modules.auth.rate_limit import SlidingWindowLimiter
from app.modules.documents import service
from app.modules.documents.file_checks import FileTooLargeError
from app.modules.documents.models import (
    Document,
    DocumentExtraction,
    DocumentType,
    ProcessingStatus,
    ReviewStatus,
)
from app.storage.provider import get_storage

router = APIRouter(prefix="/documents", tags=["documents"])
DbSession = Annotated[Session, Depends(get_db)]
CanUpload = Annotated[OrgContext, Depends(require(Permission.DOCUMENTS_UPLOAD))]
CanReview = Annotated[OrgContext, Depends(require(Permission.DOCUMENTS_REVIEW))]

upload_limiter = SlidingWindowLimiter(
    "upload", limit=get_settings().document_uploads_per_10_min, window_seconds=600
)


def _can_view(ctx: Annotated[OrgContext, Depends(require(Permission.ORG_READ))]) -> OrgContext:
    """Anyone who can read documents, or upload them (they then see only their own)."""
    if not (ctx.can(Permission.DOCUMENTS_READ) or ctx.can(Permission.DOCUMENTS_UPLOAD)):
        ctx.require(Permission.DOCUMENTS_READ)
    return ctx


Viewer = Annotated[OrgContext, Depends(_can_view)]


class JobOut(ResponseModel):
    id: uuid.UUID
    status: str
    attempts: int
    max_attempts: int
    last_error_safe: str | None
    run_after: datetime


class ExtractionOut(ResponseModel):
    id: uuid.UUID
    extraction_version: int
    based_on_extraction_id: uuid.UUID | None
    provider: str
    model: str | None
    schema_version: str
    extracted_json: dict[str, Any] | None
    confidence_json: dict[str, Any]
    validation_errors_json: list[Any]
    warnings_json: list[Any]
    review_reasons_json: list[Any]
    review_status: ReviewStatus
    reviewed_by_user_id: uuid.UUID | None
    reviewed_at: datetime | None
    created_at: datetime


class DocumentOut(ResponseModel):
    id: uuid.UUID
    document_type: DocumentType
    original_filename: str
    content_type: str
    file_size: int
    checksum_sha256: str
    source_channel: str
    processing_status: ProcessingStatus
    last_error_safe: str | None
    uploaded_by_user_id: uuid.UUID | None
    # What was created from this document (e.g. "invoice" + its id); null if nothing yet.
    related_entity_type: str | None
    related_entity_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class DocumentDetailOut(DocumentOut):
    latest_extraction: ExtractionOut | None
    active_job: JobOut | None
    source_text: str | None
    # True when the document may be reviewed again / re-processed (INV-04).
    can_rereview: bool


class UploadOut(BaseModel):
    document: DocumentOut
    duplicate: bool


class ReviewIn(RequestModel):
    base_extraction_id: uuid.UUID
    decision: Literal["accept", "reject"]
    data: dict[str, Any] | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


@router.post("", response_model=UploadOut, status_code=status.HTTP_201_CREATED)
def upload_document(
    ctx: CanUpload,
    db: DbSession,
    response: Response,
    file: Annotated[UploadFile, File(description="PDF, PNG or JPEG")],
    document_type: Annotated[DocumentType, Form()],
    process: Annotated[bool, Form()] = True,
) -> UploadOut:
    upload_limiter.hit(str(ctx.user_id), "Too many uploads. Please wait a few minutes.")
    limit = get_settings().document_max_upload_mb * 1024 * 1024
    # Sync endpoint (threadpool): DB writes and fsync must not block the event loop.
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise FileTooLargeError(
            f"Files must be {get_settings().document_max_upload_mb} MB or smaller"
        )
    if not data:
        raise FileTooLargeError("The file is empty")
    result = service.upload(
        db,
        ctx,
        get_storage(),
        data=data,
        filename=file.filename,
        document_type=document_type,
        process=process,
    )
    if result.duplicate:
        response.status_code = status.HTTP_200_OK
    return UploadOut(
        document=DocumentOut.model_validate(result.document), duplicate=result.duplicate
    )


@router.get("", response_model=Page[DocumentOut])
def list_documents(
    ctx: Viewer,
    db: DbSession,
    params: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Query(max_length=100)] = None,
    document_type: DocumentType | None = None,
    processing_status: ProcessingStatus | None = None,
) -> Page[DocumentOut]:
    stmt = service.visible_documents(ctx)
    if q:
        stmt = stmt.where(or_(Document.original_filename.ilike(f"%{escape_like(q)}%")))
    if document_type:
        stmt = stmt.where(Document.document_type == document_type)
    if processing_status:
        stmt = stmt.where(Document.processing_status == processing_status)
    stmt = apply_sort(
        stmt,
        params.sort,
        {
            "created_at": Document.created_at,
            "original_filename": Document.original_filename,
            "processing_status": Document.processing_status,
        },
        [Document.created_at.desc(), Document.id],
    )
    items, total = paginate(db, stmt, params)
    return Page(
        items=[DocumentOut.model_validate(d) for d in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


def _detail(db: Session, doc: Document) -> DocumentDetailOut:
    latest = service.latest_extraction(db, doc.id)
    job = service.active_job(db, doc)
    return DocumentDetailOut(
        **DocumentOut.model_validate(doc).model_dump(),
        latest_extraction=ExtractionOut.model_validate(latest) if latest else None,
        active_job=JobOut.model_validate(job) if job else None,
        source_text=latest.source_text if latest else None,
        can_rereview=not service.is_locked(doc)
        and doc.processing_status
        in (ProcessingStatus.COMPLETED, ProcessingStatus.EXTRACTED, ProcessingStatus.NEEDS_REVIEW),
    )


@router.get("/{document_id}", response_model=DocumentDetailOut)
def get_document(document_id: uuid.UUID, ctx: Viewer, db: DbSession) -> DocumentDetailOut:
    return _detail(db, service.get_visible(db, ctx, document_id))


@router.get(
    "/{document_id}/content",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}, "image/png": {}, "image/jpeg": {}}}},
)
def get_document_content(document_id: uuid.UUID, ctx: Viewer, db: DbSession) -> Response:
    """Authenticated, tenant-checked proxy to the immutable original (D-12)."""
    doc = service.get_visible(db, ctx, document_id)
    data = get_storage().get(doc.storage_key)
    safe_name = doc.original_filename.replace('"', "")
    return Response(
        content=data,
        media_type=doc.content_type,
        headers={
            "Content-Disposition": f'inline; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                "sandbox; default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
            ),
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/{document_id}/extractions", response_model=list[ExtractionOut])
def list_extractions(document_id: uuid.UUID, ctx: Viewer, db: DbSession) -> list[ExtractionOut]:
    doc = service.get_visible(db, ctx, document_id)
    rows = db.scalars(
        select(DocumentExtraction)
        .where(
            DocumentExtraction.organization_id == ctx.organization_id,
            DocumentExtraction.document_id == doc.id,
        )
        .order_by(DocumentExtraction.extraction_version.desc())
    )
    return [ExtractionOut.model_validate(r) for r in rows]


@router.post("/{document_id}/process", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def process_document(document_id: uuid.UUID, ctx: CanReview, db: DbSession) -> JobOut:
    doc = service.get_visible(db, ctx, document_id, for_update=True)
    job = service.request_processing(db, ctx, doc)
    return JobOut.model_validate(job)


@router.post("/{document_id}/review", response_model=DocumentDetailOut)
def review_document(
    document_id: uuid.UUID, body: ReviewIn, ctx: CanReview, db: DbSession
) -> DocumentDetailOut:
    doc = service.get_visible(db, ctx, document_id, for_update=True)
    service.review(
        db,
        ctx,
        doc,
        base_extraction_id=body.base_extraction_id,
        decision=body.decision,
        data=body.data,
        reason=body.reason,
    )
    return _detail(db, doc)
