"""Permission dependency for approval decision endpoints that audits refusals.

CLAUDE.md §11.3 scenario 7: a user whose role cannot approve at all (site supervisor, AP
specialist, auditor, admin) is refused server-side *and* the refused attempt is logged. The
plain ``require()`` dependency raises before any service code runs, so nothing was recorded
(APR-04). Use ``require_audited_decision`` instead of ``require`` on every route that records
an approval decision (approvals, purchase orders, invoices, requisitions).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import PermissionDeniedError
from app.core.permissions import Permission
from app.core.tenancy import OrgContext
from app.modules.approvals.models import ApprovalEntity, ApprovalRequest
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import OrgCtx
from app.modules.invoices.models import Invoice
from app.modules.purchase_orders.models import PurchaseOrder
from app.modules.requisitions.models import Requisition

_MODELS: dict[ApprovalEntity, type[Invoice] | type[PurchaseOrder] | type[Requisition]] = {
    ApprovalEntity.INVOICE: Invoice,
    ApprovalEntity.PURCHASE_ORDER: PurchaseOrder,
    ApprovalEntity.REQUISITION: Requisition,
}


def _target(
    db: Session, ctx: OrgContext, entity_type: ApprovalEntity | None, raw_id: str | None
) -> tuple[str, uuid.UUID, uuid.UUID | None] | None:
    """(entity_type, entity_id, approval_request_id) of the record in the caller's
    organization, or None when it does not exist there (nothing to attribute the attempt to)."""
    try:
        record_id = uuid.UUID(str(raw_id))
    except ValueError:
        return None
    if entity_type is None:
        req = db.scalars(
            select(ApprovalRequest).where(
                ApprovalRequest.organization_id == ctx.organization_id,
                ApprovalRequest.id == record_id,
            )
        ).one_or_none()
        return (req.entity_type.value, req.entity_id, req.id) if req else None
    model = _MODELS[entity_type]
    found = db.scalar(
        select(model.id).where(model.organization_id == ctx.organization_id, model.id == record_id)
    )
    return (entity_type.value, record_id, None) if found else None


def require_audited_decision(
    permission: Permission,
    entity_type: ApprovalEntity | None,
    path_param: str,
) -> Callable[..., OrgContext]:
    """Like ``require(permission)``, but a refusal is written to the audit log as
    ``approval.decision_denied`` (committed, so the 403 does not roll it back).

    ``entity_type=None`` means the path parameter is an approval request id."""

    def dependency(
        ctx: OrgCtx, request: Request, db: Annotated[Session, Depends(get_db)]
    ) -> OrgContext:
        if ctx.can(permission):
            return ctx
        target = _target(db, ctx, entity_type, request.path_params.get(path_param))
        if target is not None:
            kind, entity_id, request_id = target
            attempted = request.url.path.rstrip("/").rsplit("/", 1)[-1]
            record_audit(
                db,
                ctx=ctx,
                action="approval.decision_denied",
                entity_type=kind,
                entity_id=entity_id,
                after={
                    "approval_request_id": request_id,
                    "reason": f"Your role ({ctx.role.value}) cannot approve",
                    "attempted": attempted,
                    "missing_permission": permission.value,
                },
            )
            db.commit()
        raise PermissionDeniedError("You do not have permission to perform this action")

    return dependency
