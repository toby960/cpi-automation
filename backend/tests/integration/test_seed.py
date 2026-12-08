from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.cost_codes.models import CostCode
from app.modules.materials.models import Material
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.projects.models import Project, ProjectBudget
from app.modules.users.models import User
from app.modules.vendors.models import Vendor
from app.seed.demo import ABC_USERS, OTHER_USERS, seed

pytestmark = pytest.mark.db


def _counts(db: Session) -> tuple[int, int, int]:
    return (
        db.scalar(select(func.count()).select_from(Organization)) or 0,
        db.scalar(select(func.count()).select_from(User)) or 0,
        db.scalar(select(func.count()).select_from(OrganizationMembership)) or 0,
    )


def test_seed_is_idempotent(db: Session) -> None:
    before = _counts(db)
    first = seed(db, full=True)
    after_first = _counts(db)
    second = seed(db, full=True)
    after_second = _counts(db)

    expected_users = len(ABC_USERS) + len(OTHER_USERS)
    assert after_first == (before[0] + 2, before[1] + expected_users, before[2] + expected_users)
    assert after_second == after_first
    assert first.created > 2 + expected_users
    assert second.created == 0


def test_seed_master_data_volumes(db: Session) -> None:
    seed(db, full=True)
    abc = db.scalars(
        select(Organization).where(Organization.name == "ABC Construction Group")
    ).one()

    def count(model: type) -> int:
        return (
            db.scalar(
                select(func.count()).select_from(model).where(model.organization_id == abc.id)
            )
            or 0
        )

    assert count(Project) == 4
    assert count(Vendor) == 10
    assert count(Material) == 20
    assert count(CostCode) == 10
    assert count(ProjectBudget) == 12


def test_seed_orgs_are_flagged_as_demo_and_roles_distinct(db: Session) -> None:
    seed(db, full=True)
    orgs = db.scalars(select(Organization).where(Organization.is_demo.is_(True))).all()
    assert {o.name for o in orgs} >= {"ABC Construction Group", "Summit Builders"}
    assert len({u.role for u in ABC_USERS}) == len(ABC_USERS)
    assert all(u.email.endswith(".example") for u in ABC_USERS + OTHER_USERS)


def test_seed_purchasing_demo_story(db: Session) -> None:
    from app.modules.purchase_orders.models import PurchaseOrder
    from app.modules.receiving.models import DeliveryRecord

    seed(db, full=True)
    abc = db.scalars(
        select(Organization).where(Organization.name == "ABC Construction Group")
    ).one()
    pos = {
        p.notes: p
        for p in db.scalars(select(PurchaseOrder).where(PurchaseOrder.organization_id == abc.id))
    }
    assert pos["seed:demo-po-steel-beams"].status == "partially_received"
    assert pos["seed:demo-po-steel-beams"].total_amount == 12000
    assert pos["seed:demo-po-concrete"].status == "fully_received"
    assert pos["seed:demo-po-lumber"].status == "pending_approval"
    assert (
        db.scalar(
            select(func.count())
            .select_from(DeliveryRecord)
            .where(DeliveryRecord.organization_id == abc.id)
        )
        == 8  # 2 steel + 1 concrete + wire + fencing + HSS, plus 2 in the complete story
    )


def test_seed_invoices_cover_every_scenario(db: Session) -> None:
    from app.modules.exceptions.models import OPEN_STATUSES, WorkException
    from app.modules.invoices.models import Invoice

    seed(db, full=True)
    abc = db.scalars(
        select(Organization).where(Organization.name == "ABC Construction Group")
    ).one()
    invoices = {
        i.invoice_number: i
        for i in db.scalars(select(Invoice).where(Invoice.organization_id == abc.id))
    }
    assert len(invoices) == 10  # 8 scenario invoices + original and corrected story invoice

    def open_types(number: str) -> set[str]:
        return {
            e.exception_type
            for e in db.scalars(
                select(WorkException).where(
                    WorkException.entity_id == invoices[number].id,
                    WorkException.status.in_(OPEN_STATUSES),
                )
            )
        }

    status = {n: i.status for n, i in invoices.items()}
    assert status["INV-MCM-2201"] == "pending_approval"  # clean, $9,900: PM + controller
    assert status["INV-ABC-1051"] == "exported"  # clean, approved, exported to the mock
    assert status["INV-PSF-0907"] == "ready_for_export"  # clean partial, approved
    assert open_types("INV-ABC-1048") == {"quantity_variance"}
    assert "duplicate_invoice" in open_types("INV MCM 2201")
    assert open_types("INV-BPE-3310") == {"price_variance"}
    assert open_types("INV-CPS-5520") == {"missing_po"}
    assert open_types("INV-LR-118") == {"unknown_vendor", "missing_po"}


def test_seed_opens_approval_requests_for_pending_items(db: Session) -> None:
    from app.modules.approvals.models import ApprovalRequest, RequestStatus
    from app.modules.invoices.models import Invoice, InvoiceStatus

    seed(db, full=True)
    pending = db.scalars(select(Invoice).where(Invoice.status == InvoiceStatus.PENDING_APPROVAL))
    for inv in pending:
        assert (
            db.scalar(
                select(ApprovalRequest.id).where(
                    ApprovalRequest.entity_id == inv.id,
                    ApprovalRequest.status == RequestStatus.PENDING,
                )
            )
            is not None
        )


def test_seed_requisitions(db: Session) -> None:
    from app.modules.requisitions.models import Requisition

    seed(db, full=True)
    statuses = sorted(
        r.status.value
        for r in db.scalars(select(Requisition).where(Requisition.notes.like("seed:req-%")))
    )
    assert statuses == ["draft", "needs_information", "pending_approval", "rejected", "sourcing"]


def test_seed_accounting_exports_once_and_is_idempotent(db: Session) -> None:
    from app.modules.accounting.models import IntegrationSyncEvent, MockAccountingBill
    from app.modules.audit.models import AuditLog
    from app.modules.cost_codes.models import CostCode

    seed(db, full=True)
    seed(db, full=True)
    # INV-ABC-1051 (accounting seed) and the corrected story invoice: one bill each.
    assert db.scalar(select(func.count(MockAccountingBill.id))) == 2
    events = db.scalars(select(IntegrationSyncEvent)).all()
    assert {(e.status, e.provider) for e in events} == {("confirmed", "mock")}
    approved = db.scalars(select(AuditLog).where(AuditLog.action == "invoice.approved")).all()
    assert len(approved) == 3  # through the real approval engine, once each
    unmapped = db.scalars(select(CostCode).where(CostCode.code == "31-000")).all()
    assert all("gl_account" not in (c.external_mapping_json or {}) for c in unmapped)


def test_seed_complete_story_is_one_linked_chain(db: Session) -> None:
    """CLAUDE.md §12.1: requisition -> quotes -> PO -> 40 + 35 received -> invoice for 100
    -> 25-unit exception -> supplier asked -> corrected invoice for 75 -> approved -> exported."""
    from app.modules.audit.models import AuditLog
    from app.modules.exceptions.models import WorkException
    from app.modules.invoices.models import Invoice
    from app.modules.notifications.models import Communication
    from app.modules.purchase_orders.models import PurchaseOrder
    from app.modules.receiving.models import DeliveryRecord
    from app.modules.requisitions.models import Requisition
    from app.modules.sourcing.models import Quotation

    seed(db, full=True)
    seed(db, full=True)  # idempotent: nothing duplicated
    req = db.scalars(select(Requisition).where(Requisition.notes == "seed:story-complete")).one()
    assert req.status == "converted"
    quotes = db.scalars(select(Quotation).where(Quotation.requisition_id == req.id)).all()
    assert len(quotes) == 3
    selected = next(q for q in quotes if q.id == req.selected_quotation_id)
    po = db.scalars(select(PurchaseOrder).where(PurchaseOrder.requisition_id == req.id)).one()
    assert po.selected_quotation_id == selected.id
    assert po.status == "partially_received" and po.acknowledged_at is not None
    deliveries = db.scalars(
        select(DeliveryRecord).where(DeliveryRecord.purchase_order_id == po.id)
    ).all()
    assert len(deliveries) == 2
    invs = {
        i.invoice_number: i
        for i in db.scalars(select(Invoice).where(Invoice.purchase_order_id == po.id))
    }
    original, corrected = invs["INV-ABC-2050"], invs["INV-ABC-2050-R"]
    assert original.status == "rejected" and "Superseded" in (original.status_reason or "")
    assert original.source_document_id is not None  # came from a PDF via extraction
    exc = db.scalars(
        select(WorkException).where(
            WorkException.entity_id == original.id,
            WorkException.exception_type == "quantity_variance",
        )
    ).one()
    assert exc.amount_at_risk == 3000  # 25 beams x $120
    assert (
        db.scalar(
            select(func.count(Communication.id)).where(Communication.related_entity_id == exc.id)
        )
        == 1
    )
    assert corrected.status == "exported" and corrected.total_amount == 9000
    assert corrected.external_accounting_id
    actions = set(db.scalars(select(AuditLog.action).where(AuditLog.entity_id == corrected.id)))
    assert {"invoice.created", "invoice.approved", "invoice.exported"} <= actions


def test_default_demo_seed_is_small_and_complete(db: Session) -> None:
    """``make seed`` (and a hosted demo): one organization, the story end to end, and a clean
    invoice with a duplicate of it. No second tenant, no other test scenarios."""
    from app.modules.exceptions.models import OPEN_STATUSES, WorkException
    from app.modules.invoices.models import Invoice
    from app.modules.purchase_orders.models import PurchaseOrder
    from app.modules.requisitions.models import Requisition

    before = _counts(db)
    first = seed(db)
    second = seed(db)
    assert first.created > 0 and second.created == 0
    after = _counts(db)
    assert after == (before[0] + 1, before[1] + len(ABC_USERS), before[2] + len(ABC_USERS))
    assert not db.scalars(select(Organization).where(Organization.name == "Summit Builders")).all()

    abc = db.scalars(
        select(Organization).where(Organization.name == "ABC Construction Group")
    ).one()
    assert abc.is_demo

    def count(model: type) -> int:
        return (
            db.scalar(
                select(func.count()).select_from(model).where(model.organization_id == abc.id)
            )
            or 0
        )

    assert (count(Project), count(Vendor), count(Material), count(CostCode)) == (2, 5, 8, 5)
    assert count(PurchaseOrder) == 2  # concrete + the story PO
    assert count(Requisition) == 1  # the story requisition

    invoices = {
        i.invoice_number: i
        for i in db.scalars(select(Invoice).where(Invoice.organization_id == abc.id))
    }
    assert set(invoices) == {"INV-MCM-2201", "INV MCM 2201", "INV-ABC-2050", "INV-ABC-2050-R"}
    assert invoices["INV-MCM-2201"].status == "pending_approval"
    assert invoices["INV-ABC-2050-R"].status == "exported"
    assert invoices["INV-ABC-2050"].status == "rejected"
    duplicate = {
        e.exception_type
        for e in db.scalars(
            select(WorkException).where(
                WorkException.entity_id == invoices["INV MCM 2201"].id,
                WorkException.status.in_(OPEN_STATUSES),
            )
        )
    }
    assert "duplicate_invoice" in duplicate
