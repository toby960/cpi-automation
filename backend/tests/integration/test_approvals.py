"""Phase 6: approval workflows, separation of duties, notifications, reminders."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.extraction.pipeline import SessionScope
from app.core.permissions import Role
from app.modules.approvals import reminders
from app.modules.approvals.models import ApprovalRequest, ApprovalStep
from app.modules.audit.models import AuditLog
from app.modules.exceptions.models import WorkException
from app.modules.notifications.models import Communication, Notification
from app.modules.organizations.models import Organization
from app.modules.projects.models import ProjectAssignment
from app.modules.users.models import User
from app.workers.runner import run_once
from tests.factories import make_member
from tests.po_helpers import World, as_user, post, receive, sent_po

pytestmark = pytest.mark.db
API = "/api/v1"


def make_ap(db: Session, w: World) -> User:
    return make_member(
        db,
        db.get_one(Organization, w.project.organization_id),
        Role.AP_SPECIALIST,
        full_name="Alex AP",
    )


def clean_invoice(
    api: TestClient, w: World, db: Session, qty: str = "100", price: str = "120.00"
) -> tuple[dict[str, Any], User]:
    """A PO, full receipt and a matching invoice -> pending approval."""
    po = sent_po(api, w, qty=qty, price=price)
    as_user(api, w.site)
    receive(api, po, qty)
    ap = make_ap(db, w)
    as_user(api, ap)
    total = f"{float(qty) * float(price):.2f}"
    inv = post(
        api,
        "/invoices",
        {
            "invoice_number": f"INV-{qty}-{price}",
            "invoice_date": datetime.now(UTC).date().isoformat(),
            "vendor_id": w.vendor_id,
            "purchase_order_id": po["id"],
            "total_amount": total,
            "lines": [
                {
                    "description": "Beam",
                    "quantity": qty,
                    "unit_price": price,
                    "unit_of_measure": "ea",
                    "line_total": total,
                }
            ],
        },
        201,
    )
    assert inv["status"] == "pending_approval"
    return inv, ap


def decide(
    api: TestClient,
    inv: dict[str, Any],
    decision: str = "approve",
    comment: str | None = None,
    expect: int = 200,
) -> dict[str, Any]:
    r = api.post(
        f"{API}/invoices/{inv['id']}/approve", json={"decision": decision, "comment": comment}
    )
    assert r.status_code == expect, r.text
    result: dict[str, Any] = r.json()
    return result


def test_invoice_two_step_approval_with_notifications(
    api: TestClient, world: World, db: Session, worker_scope: SessionScope
) -> None:
    inv, ap = clean_invoice(api, world, db)  # $12,000 -> PM then controller
    approval = inv["approval"]
    assert approval["policy"]["policy_key"] == "invoice-5000-15000"
    assert [s["approver_roles"] for s in approval["steps"]] == [
        ["project_manager", "owner"],
        ["finance_controller", "owner"],
    ]

    # The PM (eligible for step 1) was notified; the controller not yet.
    def notified(user: User) -> int:
        return (
            db.scalar(
                select(func.count())
                .select_from(Notification)
                .where(
                    Notification.user_id == user.id,
                    Notification.kind == "approval_requested",
                    Notification.entity_id == inv["id"],
                )
            )
            or 0
        )

    assert notified(world.pm) == 1 and notified(world.controller) == 0

    as_user(api, world.controller)
    early = decide(api, inv, expect=403)
    assert "cannot approve this step" in early["error"]["message"]

    as_user(api, world.pm)
    after_pm = decide(api, inv, comment="Quantities confirmed on site")
    assert after_pm["status"] == "pending_approval"
    assert notified(world.controller) == 1

    as_user(api, world.controller)
    done = decide(api, inv)
    assert done["status"] == "approved"
    assert done["approval"]["status"] == "approved"
    assert [s["decided_by_name"] for s in done["approval"]["steps"]] == ["Morgan PM", "Frank"]

    # Emails go out through the job queue (mock provider), after the transaction.
    while run_once(worker_scope) is not None:
        pass
    sent = db.scalars(select(Communication).where(Communication.related_entity_id == inv["id"]))
    recipients = {c.recipient for c in sent}
    assert {world.pm.email, world.controller.email, ap.email} <= recipients
    assert all(
        c.provider == "mock" and c.status == "sent"
        for c in db.scalars(
            select(Communication).where(Communication.related_entity_id == inv["id"])
        )
    )


def test_scenario_7_site_supervisor_cannot_approve_12000_invoice(
    api: TestClient, world: World, db: Session
) -> None:
    inv, _ = clean_invoice(api, world, db)
    as_user(api, world.site)
    assert decide(api, inv, expect=403)["error"]["code"] == "permission_denied"
    as_user(api, world.owner)
    assert api.get(f"{API}/invoices/{inv['id']}").json()["status"] == "pending_approval"


def test_person_who_corrected_invoice_cannot_approve(
    api: TestClient, world: World, db: Session
) -> None:
    inv, _ = clean_invoice(api, world, db, qty="10", price="50.00")  # $500: dept-manager tier
    as_user(api, world.owner)
    corrected = api.patch(
        f"{API}/invoices/{inv['id']}", json={"version": inv["version"], "due_date": "2027-01-31"}
    ).json()
    assert corrected["approval"]["previous_requests"] == 1  # old request cancelled
    denied = decide(api, corrected, expect=403)
    assert "separation of duties" in denied["error"]["message"]
    as_user(api, world.pm)
    assert decide(api, corrected)["status"] == "approved"


def test_rejection_stops_workflow(api: TestClient, world: World, db: Session) -> None:
    inv, _ = clean_invoice(api, world, db)
    as_user(api, world.pm)
    assert decide(api, inv, "reject", expect=422)["error"]["code"] == "decision_reason_required"
    rejected = decide(api, inv, "reject", comment="Price not agreed (fictional)")
    assert rejected["status"] == "rejected"
    assert rejected["approval"]["status"] == "rejected"
    assert [s["status"] for s in rejected["approval"]["steps"]] == ["rejected", "skipped"]
    as_user(api, world.controller)
    assert decide(api, inv, expect=409)["error"]["code"] == "conflict"


def test_non_po_invoice_routes_to_controller(api: TestClient, world: World, db: Session) -> None:
    as_user(api, make_ap(db, world))
    inv = post(
        api,
        "/invoices",
        {
            "invoice_number": "NPO-1",
            "vendor_id": world.vendor_id,
            "total_amount": "300.00",
            "lines": [
                {
                    "description": "Emergency repair",
                    "quantity": "1",
                    "unit_price": "300.00",
                    "line_total": "300.00",
                }
            ],
        },
        201,
    )
    exc = next(e for e in inv["exceptions"] if e["exception_type"] == "missing_po")
    as_user(api, world.controller)
    post(
        api,
        f"/exceptions/{exc['id']}/resolve",
        {"resolution_code": "non_po_confirmed", "notes": "Approved emergency spend"},
    )
    inv = api.get(f"{API}/invoices/{inv['id']}").json()
    assert inv["approval"]["policy"]["policy_key"] == "invoice-non-po"
    as_user(api, world.pm)  # no project on a non-PO invoice: invisible to project-scoped PMs
    assert decide(api, inv, expect=404)
    as_user(api, world.controller)  # confirmed it as non-PO: may not also approve (APR-05)
    assert decide(api, inv, expect=403)
    as_user(api, world.owner)
    assert decide(api, inv)["status"] == "approved"


def test_policy_versioning_does_not_rewrite_existing_requests(
    api: TestClient, world: World, db: Session
) -> None:
    as_user(api, world.procurement)
    po = post(
        api,
        "/purchase-orders",
        {
            "project_id": str(world.project.id),
            "vendor_id": world.vendor_id,
            "lines": [
                {
                    "description": "Beam",
                    "quantity_ordered": "100",
                    "unit_of_measure": "ea",
                    "unit_price": "120",
                    "cost_code_id": world.cost_code_id,
                }
            ],
        },
        201,
    )
    po = post(api, f"/purchase-orders/{po['id']}/submit", {"version": po["version"]})
    assert len(po["approval_state"]["remaining_steps"]) == 2

    as_user(api, world.owner)
    policies = api.get(f"{API}/approval-policies").json()
    target = next(p for p in policies if p["policy_key"] == "purchase_order-5000-15000")
    body = {
        "name": target["name"],
        "document_type": "purchase_order",
        "priority": target["priority"],
        "conditions": target["conditions"],
        "steps": [{"step": 1, "any_of_roles": ["owner"]}],
    }
    bad = api.put(
        f"{API}/approval-policies/{target['id']}",
        json={**body, "steps": [{"step": 1, "any_of_roles": ["admin"]}]},
    )
    assert bad.status_code == 422
    v2 = api.put(f"{API}/approval-policies/{target['id']}", json=body).json()
    assert v2["version"] == 2 and v2["policy_key"] == target["policy_key"]
    history = api.get(f"{API}/approval-policies", params={"include_inactive": True}).json()
    assert [p["version"] for p in history if p["policy_key"] == target["policy_key"]] == [1, 2]
    assert db.scalar(
        select(Notification.id).where(
            Notification.user_id == world.controller.id, Notification.kind == "policy_changed"
        )
    )

    # The pending PO keeps the two steps it was submitted under (policy v1)...
    as_user(api, world.pm)
    still = api.get(f"{API}/purchase-orders/{po['id']}").json()
    assert len(still["approval_state"]["remaining_steps"]) == 2
    assert still["approval_state"]["policy"]["version"] == 1
    # ...while a newly submitted PO uses v2.
    as_user(api, world.procurement)
    po2 = post(
        api,
        "/purchase-orders",
        {
            "project_id": str(world.project.id),
            "vendor_id": world.vendor_id,
            "lines": [
                {
                    "description": "Beam",
                    "quantity_ordered": "50",
                    "unit_of_measure": "ea",
                    "unit_price": "120",
                    "cost_code_id": world.cost_code_id,
                }
            ],
        },
        201,
    )
    po2 = post(api, f"/purchase-orders/{po2['id']}/submit", {"version": po2["version"]})
    assert po2["approval_state"]["remaining_steps"] == [["owner"]]


def test_admin_can_configure_but_not_decide(api: TestClient, world: World, db: Session) -> None:
    admin = make_member(db, db.get_one(Organization, world.project.organization_id), Role.ADMIN)
    inv, _ = clean_invoice(api, world, db, qty="10", price="50.00")
    as_user(api, admin)
    assert api.get(f"{API}/approval-policies").status_code == 200
    assert decide(api, inv, expect=403)


def test_reassignment_to_eligible_peer(api: TestClient, world: World, db: Session) -> None:
    inv, _ = clean_invoice(api, world, db, qty="10", price="150.00")  # $1,500: PM tier
    org = db.get_one(Organization, world.project.organization_id)
    other_pm = make_member(db, org, Role.PROJECT_MANAGER, full_name="Pat Backup PM")
    step = inv["approval"]["steps"][0]
    url = f"{API}/approvals/{inv['approval']['id']}/steps/{step['id']}/reassign"

    as_user(api, world.controller)  # holds approvals:reassign
    wrong_role = api.post(
        url, json={"user_id": str(world.procurement.id), "reason": "Morgan on leave"}
    )
    assert wrong_role.status_code == 422
    unassigned = api.post(url, json={"user_id": str(other_pm.id), "reason": "Morgan on leave"})
    assert unassigned.status_code == 422 and "not assigned" in unassigned.json()["error"]["message"]
    db.add(
        ProjectAssignment(organization_id=org.id, project_id=world.project.id, user_id=other_pm.id)
    )
    db.flush()
    ok = api.post(url, json={"user_id": str(other_pm.id), "reason": "Morgan on leave"})
    assert ok.status_code == 200, ok.text
    statuses = [(s["status"], s["approver_name"]) for s in ok.json()["steps"]]
    assert statuses == [("reassigned", None), ("pending", "Pat Backup PM")]

    as_user(api, world.pm)  # original PM no longer holds the step
    assert decide(api, inv, expect=403)
    as_user(api, other_pm)
    assert decide(api, inv)["status"] == "approved"
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "approval.reassigned"))


def test_reminders_are_idempotent_and_escalate(api: TestClient, world: World, db: Session) -> None:
    inv, _ = clean_invoice(api, world, db, qty="10", price="150.00")
    request = db.get_one(ApprovalRequest, inv["approval"]["id"])
    now = datetime.now(UTC)
    request.due_at = now - timedelta(hours=1)
    db.flush()
    first = reminders.sweep(db, now)
    again = reminders.sweep(db, now)
    assert first["reminders"] >= 1 and again == {"reminders": 0, "escalations": 0}

    later = now + timedelta(days=3)
    escalated = reminders.sweep(db, later)
    assert escalated["escalations"] >= 1
    overdue = db.scalars(select(WorkException).where(WorkException.entity_id == request.id)).one()
    assert overdue.exception_type == "approval_overdue" and not overdue.blocking

    as_user(api, world.pm)
    decide(api, inv)
    db.refresh(overdue)
    assert overdue.resolution_code == "cleared_by_rematch"


def test_notifications_api(api: TestClient, world: World, db: Session) -> None:
    clean_invoice(api, world, db, qty="10", price="150.00")
    as_user(api, world.pm)
    mine = api.get(f"{API}/notifications").json()
    assert mine["unread"] >= 1
    first = mine["items"][0]
    assert post(api, f"/notifications/{first['id']}/read")["read_at"] is not None
    as_user(api, world.controller)
    assert api.post(f"{API}/notifications/{first['id']}/read").status_code == 404
    assert post(api, "/notifications/read-all")["updated"] >= 0


def test_parallel_steps_custom_policy(api: TestClient, world: World, db: Session) -> None:
    as_user(api, world.owner)
    created = api.post(
        f"{API}/approval-policies",
        json={
            "name": "Project DOB invoices: PM and controller in parallel",
            "document_type": "invoice",
            "priority": 1,
            "conditions": {"project_ids": [str(world.project.id)]},
            "steps": [
                {"step": 1, "any_of_roles": ["project_manager"], "project_scoped": True},
                {"step": 1, "any_of_roles": ["finance_controller"]},
            ],
        },
    )
    assert created.status_code == 201, created.text
    inv, _ = clean_invoice(api, world, db, qty="10", price="150.00")
    assert inv["approval"]["policy"]["name"].startswith("Project DOB")
    as_user(api, world.controller)  # parallel: controller may go first
    assert decide(api, inv)["status"] == "pending_approval"
    as_user(api, world.pm)
    assert decide(api, inv)["status"] == "approved"
    steps = db.scalars(
        select(ApprovalStep).where(ApprovalStep.approval_request_id == inv["approval"]["id"])
    ).all()
    assert {s.step_number for s in steps} == {1}


def test_backfill_converts_legacy_po_approvals(db: Session, world: World) -> None:
    from datetime import date
    from decimal import Decimal

    from app.modules.approvals import backfill
    from app.modules.purchase_orders.models import (
        ApprovalDecision,
        POStatus,
        PurchaseOrder,
        PurchaseOrderApproval,
    )

    org_id = world.project.organization_id

    def po(status: POStatus, number: str) -> PurchaseOrder:
        p = PurchaseOrder(
            organization_id=org_id,
            po_number=number,
            project_id=world.project.id,
            vendor_id=world.vendor_id,
            status=status,
            order_date=date(2026, 1, 1),
            currency="USD",
            subtotal=Decimal("600.00"),
            tax_amount=Decimal("0"),
            shipping_amount=Decimal("0"),
            total_amount=Decimal("600.00"),
            created_by_user_id=world.procurement.id,
            sent_revision=1,
        )
        db.add(p)
        db.flush()
        return p

    approved = po(POStatus.SENT, "PO-LEGACY-1")
    db.add(
        PurchaseOrderApproval(
            organization_id=org_id,
            purchase_order_id=approved.id,
            revision=1,
            step_index=0,
            approver_user_id=world.pm.id,
            approver_role="project_manager",
            decision=ApprovalDecision.APPROVED,
            policy_version="demo-thresholds.v1",
            amount_at_decision=Decimal("600.00"),
        )
    )
    waiting = po(POStatus.PENDING_APPROVAL, "PO-LEGACY-2")
    db.flush()

    first = backfill.run(db)
    second = backfill.run(db)
    assert first["legacy_requests"] >= 1 and first["opened"] >= 1
    assert second == {"legacy_requests": 0, "opened": 0}  # rerunnable
    legacy = db.scalars(
        select(ApprovalRequest).where(ApprovalRequest.entity_id == approved.id)
    ).one()
    assert legacy.status == "approved"
    assert legacy.policy_snapshot_json["migrated_from"] == "purchase_order_approvals"
    assert db.scalar(
        select(ApprovalRequest.id).where(
            ApprovalRequest.entity_id == waiting.id, ApprovalRequest.status == "pending"
        )
    )


def test_unapproved_vendor_policy_condition_is_applied(
    api: TestClient, world: World, db: Session
) -> None:
    from app.modules.vendors.models import Vendor

    as_user(api, world.owner)
    created = api.post(
        f"{API}/approval-policies",
        json={
            "name": "Invoices from unapproved vendors: owner",
            "document_type": "invoice",
            "priority": 1,
            "conditions": {"vendor_approved": False},
            "steps": [{"step": 1, "any_of_roles": ["owner"]}],
        },
    )
    assert created.status_code == 201, created.text
    inv, ap = clean_invoice(api, world, db, qty="10")
    assert inv["approval"]["policy"]["name"] != "Invoices from unapproved vendors: owner"

    # A PO issued while the vendor was approved; the vendor then loses approved status
    # before its invoice arrives. The invoice must route to the unapproved-vendor policy.
    po = sent_po(api, world, qty="5")
    as_user(api, world.site)
    receive(api, po, "5")
    db.get_one(Vendor, world.vendor_id).approved_vendor = False
    db.flush()
    as_user(api, ap)
    inv2 = post(
        api,
        "/invoices",
        {
            "invoice_number": "INV-UNAPPROVED-1",
            "vendor_id": world.vendor_id,
            "purchase_order_id": po["id"],
            "total_amount": "600.00",
            "lines": [
                {
                    "description": "Beam",
                    "quantity": "5",
                    "unit_price": "120.00",
                    "line_total": "600.00",
                }
            ],
        },
        201,
    )
    assert inv2["approval"]["policy"]["name"] == "Invoices from unapproved vendors: owner"


def test_step_needing_two_distinct_approvers_and_deactivation(
    api: TestClient, world: World, db: Session
) -> None:
    org = db.get_one(Organization, world.project.organization_id)
    second_controller = make_member(db, org, Role.FINANCE_CONTROLLER, full_name="Fiona")
    as_user(api, world.owner)
    created = api.post(
        f"{API}/approval-policies",
        json={
            "name": "Invoices: two controllers",
            "document_type": "invoice",
            "priority": 1,
            "conditions": {},
            "steps": [{"step": 1, "any_of_roles": ["finance_controller"], "count": 2}],
        },
    )
    assert created.status_code == 201, created.text
    inv, _ = clean_invoice(api, world, db, qty="10")
    assert inv["approval"]["policy"]["name"] == "Invoices: two controllers"
    as_user(api, world.controller)
    assert decide(api, inv)["status"] == "pending_approval"
    decide(api, inv, expect=403)  # the same person cannot fill the second slot
    as_user(api, second_controller)
    assert decide(api, inv)["status"] == "approved"

    # Deactivated: the next submission falls back to the default tiers.
    as_user(api, world.owner)
    r = api.post(f"{API}/approval-policies/{created.json()['id']}/deactivate")
    assert r.status_code == 200, r.text
    inv2, _ = clean_invoice(api, world, db, qty="5")
    assert inv2["approval"]["policy"]["name"] != "Invoices: two controllers"
