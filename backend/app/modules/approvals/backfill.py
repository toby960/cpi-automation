"""One-time, rerunnable carry-over into the Phase 6 approval engine.

- Phase 4 ``purchase_order_approvals`` rows become completed approval requests
  (history is preserved, nothing is deleted).
- POs / invoices waiting for approval but with no active request get one.

Run: ``python -m app.modules.approvals.backfill`` (``make seed`` also runs it).
Limitation: partial approvals recorded under Phase 4 for a PO that is *still*
pending are not carried into the new request; it restarts from step 1 (D-46).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.approvals import service
from app.modules.approvals.models import (
    ApprovalEntity,
    ApprovalPolicy,
    ApprovalRequest,
    ApprovalStep,
    RequestStatus,
    StepStatus,
)
from app.modules.invoices import service as invoices
from app.modules.invoices.models import Invoice, InvoiceStatus
from app.modules.organizations.models import Organization
from app.modules.purchase_orders.models import (
    ApprovalDecision,
    POStatus,
    PurchaseOrder,
    PurchaseOrderApproval,
)


def run(db: Session) -> dict[str, int]:
    counts = {"legacy_requests": 0, "opened": 0}
    for org in db.scalars(select(Organization)):
        service.ensure_default_policies(db, org.id)
        legacy = db.scalars(
            select(PurchaseOrderApproval).where(PurchaseOrderApproval.organization_id == org.id)
        )
        grouped: dict[tuple[object, int], list[PurchaseOrderApproval]] = defaultdict(list)
        for row in legacy:
            grouped[(row.purchase_order_id, row.revision)].append(row)
        any_policy = db.scalars(
            select(ApprovalPolicy).where(
                ApprovalPolicy.organization_id == org.id,
                ApprovalPolicy.document_type == ApprovalEntity.PURCHASE_ORDER,
            )
        ).first()
        for (po_id, revision), rows in grouped.items():
            exists = db.scalar(
                select(ApprovalRequest.id).where(
                    ApprovalRequest.entity_id == po_id, ApprovalRequest.entity_revision == revision
                )
            )
            if exists or any_policy is None:
                continue
            po = db.get_one(PurchaseOrder, po_id)
            rejected = any(r.decision is ApprovalDecision.REJECTED for r in rows)
            done = (
                rejected
                or po.revision > revision
                or po.status not in (POStatus.DRAFT, POStatus.PENDING_APPROVAL)
            )
            if not done:
                continue  # still pending: handled below with a fresh request
            last = max(r.created_at for r in rows)
            request = ApprovalRequest(
                organization_id=org.id,
                entity_type=ApprovalEntity.PURCHASE_ORDER,
                entity_id=po_id,
                entity_revision=revision,
                policy_id=any_policy.id,
                policy_version=0,
                policy_snapshot_json={
                    "policy_key": rows[0].policy_version,
                    "version": 0,
                    "migrated_from": "purchase_order_approvals",
                },
                amount=rows[0].amount_at_decision,
                currency=po.currency,
                project_id=po.project_id,
                requested_by_user_id=po.created_by_user_id,
                excluded_user_ids_json=[str(po.created_by_user_id)],
                status=RequestStatus.REJECTED if rejected else RequestStatus.APPROVED,
                completed_at=last,
            )
            db.add(request)
            db.flush()
            for r in rows:
                db.add(
                    ApprovalStep(
                        organization_id=org.id,
                        approval_request_id=request.id,
                        step_number=(r.step_index or 0) + 1,
                        approver_roles_json=[r.approver_role],
                        status=StepStatus.APPROVED
                        if r.decision is ApprovalDecision.APPROVED
                        else StepStatus.REJECTED,
                        decided_by_user_id=r.approver_user_id,
                        decided_role=r.approver_role,
                        decision_comment=r.comment,
                        decided_at=r.created_at,
                    )
                )
            counts["legacy_requests"] += 1
        db.flush()

        for po in db.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.organization_id == org.id,
                PurchaseOrder.status == POStatus.PENDING_APPROVAL,
            )
        ):
            if service.active_request(db, org.id, ApprovalEntity.PURCHASE_ORDER, po.id) is None:
                service.open_request(
                    db,
                    organization_id=org.id,
                    actor=None,
                    entity_type=ApprovalEntity.PURCHASE_ORDER,
                    entity_id=po.id,
                    entity_revision=po.revision,
                    amount=po.total_amount,
                    currency=po.currency,
                    project_id=po.project_id,
                    requested_by=po.created_by_user_id,
                    excluded_user_ids={po.created_by_user_id},
                )
                counts["opened"] += 1
        for inv in db.scalars(
            select(Invoice).where(
                Invoice.organization_id == org.id, Invoice.status == InvoiceStatus.PENDING_APPROVAL
            )
        ):
            if service.active_request(db, org.id, ApprovalEntity.INVOICE, inv.id) is None:
                service.open_request(
                    db,
                    organization_id=org.id,
                    actor=None,
                    entity_type=ApprovalEntity.INVOICE,
                    entity_id=inv.id,
                    entity_revision=inv.version,
                    amount=inv.total_amount,
                    currency=inv.currency,
                    project_id=inv.project_id,
                    requested_by=inv.created_by_user_id,
                    excluded_user_ids=invoices.invoice_editors(db, inv),
                    non_po=inv.purchase_order_id is None,
                )
                counts["opened"] += 1
    db.flush()
    return counts


def main() -> None:
    from app import models  # noqa: F401
    from app.core.database import get_session_factory

    with get_session_factory()() as db:
        result = run(db)
        db.commit()
    print(f"Approval backfill ({datetime.now(UTC):%Y-%m-%d %H:%M} UTC): {result}")


if __name__ == "__main__":
    main()
