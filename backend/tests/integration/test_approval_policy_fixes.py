"""QA fixes for approvals (the QA_APPROVALS_ACCOUNTING_REPORTS QA review, APR-*)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.core.tenancy import OrgContext
from app.modules.approvals import reminders, rules
from app.modules.approvals import service as approvals
from app.modules.approvals.models import ApprovalEntity, ApprovalRequest
from app.modules.audit.models import AuditLog
from app.modules.notifications.models import Notification
from app.modules.organizations.models import Organization
from tests.factories import make_member
from tests.integration.test_approvals import clean_invoice, decide
from tests.po_helpers import World, as_user, po_body, post

pytestmark = pytest.mark.db
API = "/api/v1"


def policy(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "QA policy",
        "document_type": "purchase_order",
        "priority": 7,
        "conditions": {"min_amount": "777", "max_amount": "778"},
        "steps": [{"step": 1, "any_of_roles": ["owner"]}],
        "due_hours": 48,
    }
    body.update(overrides)
    return body


def org_of(db: Session, w: World) -> Organization:
    return db.get_one(Organization, w.project.organization_id)


# --- APR-01 / APR-02: typed conditions -------------------------------------------------------


@pytest.mark.parametrize(
    "conditions",
    [
        {"min_amount": "abc"},
        {"max_amount": "xyz"},
        {"min_amount": "NaN"},
        {"min_amount": [1]},
        {"max_amount": "Infinity"},
        {"min_amount": "1e30"},
        {"min_amount": "-5"},
        {"non_po": "false"},
        {"vendor_approved": "no"},
        {"project_ids": "abc"},
        {"project_ids": ["not-a-uuid"]},
        {"colour": "red"},
    ],
)
def test_malformed_conditions_are_422_not_500(
    api: TestClient, world: World, conditions: dict[str, Any]
) -> None:
    as_user(api, world.owner)
    doc = "invoice" if {"non_po"} & set(conditions) else "purchase_order"
    r = api.post(f"{API}/approval-policies", json=policy(conditions=conditions, document_type=doc))
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "approval_policy_invalid"


def test_condition_types_and_document_type_rules(api: TestClient, world: World) -> None:
    as_user(api, world.owner)
    non_po_on_po = api.post(f"{API}/approval-policies", json=policy(conditions={"non_po": True}))
    assert non_po_on_po.status_code == 422
    assert "only applies to invoice" in non_po_on_po.json()["error"]["message"]
    dup_roles = api.post(
        f"{API}/approval-policies",
        json=policy(steps=[{"step": 1, "any_of_roles": ["owner", "owner"]}]),
    )
    assert dup_roles.status_code == 422
    ok = post(
        api,
        "/approval-policies",
        policy(
            document_type="invoice",
            conditions={"non_po": False, "min_amount": 10, "max_amount": "20.5"},
        ),
        201,
    )
    # Stored normalized: real booleans and decimal strings.
    assert ok["conditions"] == {"non_po": False, "min_amount": "10", "max_amount": "20.5"}


def test_legacy_string_flags_are_not_truthy() -> None:
    facts = rules.RequestFacts(Decimal("100"), None, non_po=True)
    assert not rules.matches({"non_po": "false"}, facts)
    assert rules.matches({"non_po": "true"}, facts)
    assert not rules.matches({"min_amount": "abc"}, facts)
    assert not rules.matches({"project_ids": "abc"}, facts)


# --- APR-03: policies that can never complete; reassign; re-route ----------------------------


def test_policy_needing_same_person_twice_is_refused(api: TestClient, world: World) -> None:
    as_user(api, world.owner)
    r = api.post(
        f"{API}/approval-policies",
        json=policy(
            steps=[
                {"step": 1, "any_of_roles": ["owner"]},
                {"step": 1, "any_of_roles": ["finance_controller"]},
                {"step": 2, "any_of_roles": ["owner"]},
            ]
        ),
    )
    assert r.status_code == 422 and "cannot be filled" in r.json()["error"]["message"]
    too_many = api.post(
        f"{API}/approval-policies",
        json=policy(steps=[{"step": 1, "any_of_roles": ["finance_controller"], "count": 5}]),
    )
    assert too_many.status_code == 422
    # Two distinct people exist for owner + controller: fine.
    post(
        api,
        "/approval-policies",
        policy(
            steps=[
                {"step": 1, "any_of_roles": ["owner"]},
                {"step": 2, "any_of_roles": ["finance_controller"]},
            ]
        ),
        201,
    )


def _po_777(api: TestClient, w: World) -> dict[str, Any]:
    as_user(api, w.procurement)
    po = post(api, "/purchase-orders", po_body(w, qty="1", price="777.00"), 201)
    return post(api, f"/purchase-orders/{po['id']}/submit", {"version": po["version"]})


def test_reassign_refuses_decided_user_and_reroute_unsticks(
    api: TestClient, world: World, db: Session
) -> None:
    # Owner -> owner chain; needs two owners to be saved.
    make_member(db, org_of(db, world), Role.OWNER, full_name="Second Owner")
    as_user(api, world.owner)
    post(
        api,
        "/approval-policies",
        policy(
            steps=[
                {"step": 1, "any_of_roles": ["owner"]},
                {"step": 2, "any_of_roles": ["owner"]},
            ]
        ),
        201,
    )
    po = _po_777(api, world)
    request = db.scalars(select(ApprovalRequest).where(ApprovalRequest.entity_id == po["id"])).one()
    request_id = str(request.id)
    as_user(api, world.owner)
    post(api, f"/approvals/{request_id}/decision", {"decision": "approve"})
    state = api.get(f"{API}/approvals/{request_id}").json()
    step2 = next(s for s in state["steps"] if s["step_number"] == 2)
    # The owner already decided: reassigning step 2 to them would create a dead slot.
    r = api.post(
        f"{API}/approvals/{request_id}/steps/{step2['id']}/reassign",
        json={"user_id": str(world.owner.id), "reason": "try"},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "reassign_target_invalid"

    # Way out of a stuck request: owner/finance re-route it under current policies (audited).
    as_user(api, world.pm)
    denied = api.post(f"{API}/approvals/{request_id}/reroute", json={"reason": "stuck"})
    assert denied.status_code in (403, 404)
    as_user(api, world.owner)
    rerouted = post(api, f"/approvals/{request_id}/reroute", {"reason": "Second owner left"})
    assert rerouted["id"] != request_id and rerouted["status"] == "pending"
    old = db.get_one(ApprovalRequest, request.id)
    db.refresh(old)
    assert old.status.value == "cancelled"
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "approval.rerouted"))


# --- APR-04: refused attempts by roles without approval permission are audited ---------------


def test_unauthorized_role_attempt_is_audited(api: TestClient, world: World, db: Session) -> None:
    inv, ap = clean_invoice(api, world, db)  # $12,000 -> PM + controller
    request_id = inv["approval"]["id"]
    for user in (world.site, ap):
        as_user(api, user)
        r = api.post(f"{API}/approvals/{request_id}/decision", json={"decision": "approve"})
        assert r.status_code == 403
        row = db.scalars(
            select(AuditLog).where(
                AuditLog.action == "approval.decision_denied", AuditLog.actor_id == user.id
            )
        ).one()
        assert row.entity_type == "invoice" and str(row.entity_id) == inv["id"]
        assert "cannot approve" in row.after_json["reason"]
    # Unknown id: refused, nothing to attribute it to.
    as_user(api, world.site)
    r = api.post(
        f"{API}/approvals/00000000-0000-0000-0000-000000000000/decision",
        json={"decision": "approve"},
    )
    assert r.status_code == 403


# --- TRIAGE decision 2: policy changes notify owners and finance ------------------------------


def test_policy_changes_notify_owners_and_finance(
    api: TestClient, world: World, db: Session
) -> None:
    admin = make_member(db, org_of(db, world), Role.ADMIN, full_name="Ada Admin")
    as_user(api, admin)
    created = post(api, "/approval-policies", policy(), 201)
    updated = post_put(api, f"/approval-policies/{created['id']}", policy(name="QA policy 2"))
    post(api, f"/approval-policies/{updated['id']}/deactivate")

    def kinds(user_id: Any) -> list[str]:
        return list(
            db.scalars(
                select(Notification.title).where(
                    Notification.user_id == user_id, Notification.kind == "policy_changed"
                )
            )
        )

    for user in (world.owner, world.controller):
        titles = kinds(user.id)
        assert any("created" in t for t in titles)
        assert any("updated" in t for t in titles)
        assert any("deactivated" in t for t in titles)
    assert kinds(admin.id) == []  # the actor is not notified about their own change


def post_put(api: TestClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    r = api.put(f"{API}{path}", json=body)
    assert r.status_code == 200, r.text
    result: dict[str, Any] = r.json()
    return result


# --- APR-07 / APR-08: priority ties, deactivate guard and reactivate -------------------------


def test_overlapping_priority_tie_is_refused(api: TestClient, world: World) -> None:
    as_user(api, world.owner)
    post(api, "/approval-policies", policy(name="Tie A", conditions={}), 201)
    tie = api.post(f"{API}/approval-policies", json=policy(name="Tie B", conditions={}))
    assert tie.status_code == 422 and "Priority 7" in tie.json()["error"]["message"]
    # Same priority, disjoint ranges: allowed.
    post(api, "/approval-policies", policy(name="Tie C", priority=8, conditions={}), 201)
    post(
        api,
        "/approval-policies",
        policy(name="Other doc type", document_type="invoice", conditions={}),
        201,
    )


def test_deactivate_twice_conflicts_and_reactivate_restores(
    api: TestClient, world: World, db: Session
) -> None:
    as_user(api, world.owner)
    p = post(api, "/approval-policies", policy(), 201)
    post(api, f"/approval-policies/{p['id']}/deactivate")
    assert api.post(f"{API}/approval-policies/{p['id']}/deactivate").status_code == 409
    row = db.scalars(select(AuditLog).where(AuditLog.action == "approval_policy.deactivated")).one()
    assert row.before_json["active"] is True and row.after_json["active"] is False
    restored = post(api, f"/approval-policies/{p['id']}/reactivate", expect=201)
    assert restored["active"] is True and restored["version"] == 2
    assert restored["policy_key"] == p["policy_key"]
    assert api.post(f"{API}/approval-policies/{p['id']}/reactivate").status_code == 409


# --- APR-09 / APR-10 / APR-11: reassign edges, idempotent repeat, error codes ----------------


def test_reassign_noop_and_future_step(api: TestClient, world: World, db: Session) -> None:
    inv, _ = clean_invoice(api, world, db)  # step 1 PM, step 2 controller
    request_id = inv["approval"]["id"]
    step1, step2 = inv["approval"]["steps"]
    as_user(api, world.owner)
    other_ctrl = make_member(db, org_of(db, world), Role.FINANCE_CONTROLLER, full_name="Fay")
    r = api.post(
        f"{API}/approvals/{request_id}/steps/{step2['id']}/reassign",
        json={"user_id": str(other_ctrl.id), "reason": "Frank on leave"},
    )
    assert r.status_code == 200, r.text
    new_slot = next(s for s in r.json()["steps"] if s["approver_name"] == "Fay")
    assert new_slot["due_at"] is None  # set when step 2 becomes current
    assert (
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == other_ctrl.id, Notification.kind == "approval_requested")
        )
        == 0
    )
    again = api.post(
        f"{API}/approvals/{request_id}/steps/{new_slot['id']}/reassign",
        json={"user_id": str(other_ctrl.id), "reason": "no-op"},
    )
    assert again.status_code == 422
    as_user(api, world.pm)
    decide(api, inv)
    state = api.get(f"{API}/approvals/{request_id}").json()
    fay = next(
        s for s in state["steps"] if s["approver_name"] == "Fay" and s["status"] == "pending"
    )
    assert fay["due_at"] is not None
    assert step1["status"] == "pending"


def test_repeated_identical_decision_after_completion_is_idempotent(
    api: TestClient, world: World, db: Session
) -> None:
    inv, _ = clean_invoice(api, world, db, qty="10", price="150.00")  # PM only
    request_id = inv["approval"]["id"]
    as_user(api, world.pm)
    first = post(api, f"/approvals/{request_id}/decision", {"decision": "approve"})
    assert first["status"] == "approved"
    again = post(api, f"/approvals/{request_id}/decision", {"decision": "approve"})
    assert again["status"] == "approved"
    assert not db.scalar(select(AuditLog.id).where(AuditLog.action == "approval.decision_denied"))
    # Approval-needed notifications are closed once the request completes (APR-12).
    open_needed = db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.entity_id == inv["id"],
            Notification.kind == "approval_requested",
            Notification.read_at.is_(None),
        )
    )
    assert open_needed == 0


def test_notification_titles_use_record_number(api: TestClient, world: World, db: Session) -> None:
    inv, _ = clean_invoice(api, world, db, qty="10", price="150.00")
    title = db.scalars(
        select(Notification.title).where(
            Notification.user_id == world.pm.id,
            Notification.kind == "approval_requested",
            Notification.entity_id == inv["id"],
        )
    ).first()
    assert title == f"Approval needed: Invoice {inv['invoice_number']} ($1,500.00)"


# --- APR-13: real totals -------------------------------------------------------------------------


def test_approvals_list_total_is_real(api: TestClient, world: World, db: Session) -> None:
    clean_invoice(api, world, db, qty="10", price="150.00")
    clean_invoice(api, world, db, qty="11", price="150.00")
    as_user(api, world.owner)
    page = api.get(f"{API}/approvals", params={"scope": "all", "status": "all", "limit": 1})
    body = page.json()
    assert len(body["items"]) == 1 and body["total"] >= 4  # 2 invoices + their POs


# --- APR-14: reminders per 24 h since due, per-policy escalation -------------------------------


def test_reminders_dedupe_by_period_not_utc_day(api: TestClient, world: World, db: Session) -> None:
    inv, _ = clean_invoice(api, world, db, qty="10", price="150.00")
    org_of(db, world).timezone = "America/Chicago"
    request = db.get_one(ApprovalRequest, inv["approval"]["id"])
    due = datetime(2026, 12, 3, 23, 0, tzinfo=UTC)
    request.due_at = due
    db.flush()
    before_midnight = reminders.sweep(db, due + timedelta(minutes=30))
    after_midnight = reminders.sweep(db, due + timedelta(hours=1, minutes=30))
    assert before_midnight["reminders"] >= 1 and after_midnight["reminders"] == 0
    assert reminders.sweep(db, due + timedelta(hours=25))["reminders"] >= 1
    # Escalation follows the policy's due_hours (48 h for defaults).
    assert reminders.sweep(db, due + timedelta(hours=47))["escalations"] == 0
    assert reminders.sweep(db, due + timedelta(hours=49))["escalations"] >= 1
    # Capped: nothing after MAX_PERIODS days.
    assert reminders.sweep(db, due + timedelta(days=30)) == {"reminders": 0, "escalations": 0}
    body = db.scalars(
        select(Notification.body).where(Notification.kind == "approval_reminder")
    ).first()
    assert body == "Step 1 was due 2026-12-03 17:00 (America/Chicago)."


# --- APR-15: thresholds are in the organization currency ----------------------------------------


def test_foreign_currency_amount_cannot_be_routed(world: World, db: Session) -> None:
    org = org_of(db, world)
    ctx = OrgContext(org.id, world.owner.id, Role.OWNER, org.id)
    with pytest.raises(rules.NoPolicyError, match="currency conversion"):
        approvals.open_request(
            db,
            organization_id=org.id,
            actor=ctx,
            entity_type=ApprovalEntity.INVOICE,
            entity_id=org.id,
            entity_revision=1,
            amount=Decimal("900"),
            currency="JPY",
            project_id=None,
            requested_by=None,
            excluded_user_ids=set(),
        )


def test_reassign_targets_lists_only_valid_people(
    api: TestClient, world: World, db: Session
) -> None:
    inv, _ = clean_invoice(api, world, db)  # step 1 PM/owner (project), step 2 controller/owner
    request_id = inv["approval"]["id"]
    step2 = inv["approval"]["steps"][1]
    as_user(api, world.owner)
    r = api.get(f"{API}/approvals/{request_id}/steps/{step2['id']}/reassign-targets")
    assert r.status_code == 200, r.text
    names = {u["full_name"] for u in r.json()}
    assert names == {"Frank", "Olivia"}
