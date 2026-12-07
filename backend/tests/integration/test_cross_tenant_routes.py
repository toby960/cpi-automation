"""Scenario 8 (cross-tenant access), applied to EVERY route that takes an ID.

Routes are discovered from the app, so adding an endpoint without a case here
fails ``test_every_id_route_is_covered``. Each request targets a record owned by
another organization and must return 404 with no data disclosed. Bodies are
valid, so a 404 proves the tenant check (not input validation) rejected it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.main import create_app
from app.modules.ai_assist.models import AISuggestion, SuggestionSource
from app.modules.approvals.models import (
    ApprovalEntity,
    ApprovalPolicy,
    ApprovalRequest,
    ApprovalStep,
    RequestStatus,
)
from app.modules.approvals.service import ensure_default_policies
from app.modules.exceptions.models import ExceptionSeverity, WorkException
from app.modules.invoices.models import Invoice, InvoiceStatus
from app.modules.notifications.models import Notification
from app.modules.purchase_orders.models import POStatus, PurchaseOrder, PurchaseOrderLine
from app.modules.receiving.models import DeliveryLine, DeliveryRecord, DeliveryStatus
from app.modules.requisitions.models import Requisition, RequisitionStatus
from app.modules.sourcing.models import RFQ, Quotation, QuotationLine
from tests.factories import login, make_member, make_org
from tests.pdf_builder import build_pdf

pytestmark = pytest.mark.db

API = "/api/v1"

# (METHOD, path template) -> JSON body (None for no body).
CASES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("GET", "/projects/{project_id}"): None,
    ("PATCH", "/projects/{project_id}"): {"version": 1, "name": "hijack"},
    ("GET", "/projects/{project_id}/members"): None,
    ("POST", "/projects/{project_id}/members"): {"user_id": "{own_user_id}"},
    ("DELETE", "/projects/{project_id}/members/{user_id}"): None,
    ("GET", "/projects/{project_id}/budget"): None,
    ("GET", "/projects/{project_id}/budget/history"): None,
    ("POST", "/projects/{project_id}/budget-revisions"): {
        "cost_code_id": "{cost_code_id}",
        "budget_amount": "1",
        "effective_date": "2026-01-01",
    },
    ("GET", "/vendors/{vendor_id}"): None,
    ("GET", "/vendors/{vendor_id}/activity"): None,
    ("PATCH", "/vendors/{vendor_id}"): {"version": 1, "display_name": "hijack"},
    ("GET", "/materials/{material_id}"): None,
    ("PATCH", "/materials/{material_id}"): {"version": 1, "name": "hijack"},
    ("GET", "/cost-codes/{cost_code_id}"): None,
    ("PATCH", "/cost-codes/{cost_code_id}"): {"version": 1, "name": "hijack"},
    ("GET", "/documents/{document_id}"): None,
    ("GET", "/documents/{document_id}/content"): None,
    ("GET", "/documents/{document_id}/extractions"): None,
    ("POST", "/documents/{document_id}/process"): None,
    ("POST", "/documents/{document_id}/review"): {
        "base_extraction_id": "{document_id}",
        "decision": "reject",
        "reason": "x",
    },
    ("GET", "/purchase-orders/{po_id}"): None,
    ("PATCH", "/purchase-orders/{po_id}"): {"version": 1, "notes": "hijack"},
    ("POST", "/purchase-orders/{po_id}/submit"): {"version": 1},
    ("POST", "/purchase-orders/{po_id}/approve"): {"version": 1},
    ("POST", "/purchase-orders/{po_id}/reject"): {"version": 1, "reason": "hijack"},
    ("POST", "/purchase-orders/{po_id}/send"): {"version": 1},
    ("POST", "/purchase-orders/{po_id}/acknowledge"): {"version": 1},
    ("POST", "/purchase-orders/{po_id}/revise"): {
        "version": 1,
        "reason": "hijack",
        "lines": [
            {
                "description": "x",
                "quantity_ordered": "1",
                "unit_of_measure": "ea",
                "unit_price": "1",
            }
        ],
    },
    ("POST", "/purchase-orders/{po_id}/cancel"): {"version": 1, "reason": "hijack"},
    ("POST", "/purchase-orders/{po_id}/close"): {"version": 1, "reason": "hijack"},
    ("GET", "/deliveries/{delivery_id}"): None,
    ("POST", "/deliveries/{delivery_id}/reverse"): {"reason": "hijack"},
    ("POST", "/deliveries/{delivery_id}/dispute"): {"reason": "hijack"},
    ("GET", "/invoices/{invoice_id}"): None,
    ("PATCH", "/invoices/{invoice_id}"): {"version": 1, "total_amount": "1.00"},
    ("POST", "/invoices/{invoice_id}/match"): {"version": 1},
    ("POST", "/invoices/{invoice_id}/reject"): {"version": 1, "reason": "hijack"},
    ("GET", "/invoices/{invoice_id}/export-preview"): None,
    ("GET", "/invoices/{invoice_id}/timeline"): None,
    ("PATCH", "/organizations/current/members/{membership_id}"): {"status": "disabled"},
    ("POST", "/organizations/current/members/{membership_id}/invite-link"): None,
    ("POST", "/organizations/current/members/{membership_id}/password-reset"): None,
    ("GET", "/purchase-orders/{po_id}/timeline"): None,
    ("POST", "/invoices/{invoice_id}/prepare-export"): {"version": 1},
    ("POST", "/invoices/{invoice_id}/export"): None,
    ("POST", "/invoices/{invoice_id}/export/abandon"): {"reason": "hijack"},
    ("POST", "/invoices/{invoice_id}/export/manual-confirm"): {
        "version": 1,
        "external_reference": "HIJACK-1",
    },
    ("PUT", "/accounting/mappings/vendors/{vendor_id}"): {"external_accounting_id": "HIJACK"},
    ("PUT", "/accounting/mappings/cost-codes/{cost_code_id}"): {"gl_account": "9999"},
    ("GET", "/exceptions/{exception_id}"): None,
    ("POST", "/exceptions/{exception_id}/assign"): {"user_id": None},
    ("POST", "/exceptions/{exception_id}/waiting"): {"note": "hijack"},
    ("GET", "/exceptions/{exception_id}/supplier-message"): None,
    ("POST", "/exceptions/{exception_id}/contact-supplier"): {
        "recipient": "x@example.test",
        "subject": "hijack",
        "body": "hijack message body",
    },
    ("GET", "/exceptions/{exception_id}/communications"): None,
    ("POST", "/exceptions/{exception_id}/resolve"): {
        "resolution_code": "resolved_externally",
        "notes": "hijack",
    },
    ("GET", "/approvals/{request_id}"): None,
    ("POST", "/approvals/{request_id}/decision"): {"decision": "approve"},
    ("POST", "/approvals/{request_id}/steps/{step_id}/reassign"): {
        "user_id": "{own_user_id}",
        "reason": "hijack",
    },
    ("GET", "/approvals/{request_id}/steps/{step_id}/reassign-targets"): None,
    ("POST", "/approvals/{request_id}/reroute"): {"reason": "hijack"},
    ("POST", "/invoices/{invoice_id}/approve"): {"decision": "approve"},
    ("PUT", "/approval-policies/{policy_id}"): {
        "name": "hijack",
        "document_type": "invoice",
        "priority": 1,
        "conditions": {},
        "steps": [{"step": 1, "any_of_roles": ["owner"]}],
    },
    ("POST", "/approval-policies/{policy_id}/deactivate"): None,
    ("POST", "/approval-policies/{policy_id}/reactivate"): None,
    ("POST", "/notifications/{notification_id}/read"): None,
    ("GET", "/requisitions/{req_id}"): None,
    ("PATCH", "/requisitions/{req_id}"): {"version": 1, "notes": "hijack"},
    ("POST", "/requisitions/{req_id}/submit"): {"version": 1},
    ("POST", "/requisitions/{req_id}/request-information"): {"version": 1, "message": "hijack"},
    ("POST", "/requisitions/{req_id}/cancel"): {"version": 1, "reason": "hijack"},
    ("POST", "/requisitions/{req_id}/rfqs"): {"vendor_ids": ["{vendor_id}"]},
    ("POST", "/rfqs/{rfq_id}/send"): None,
    ("POST", "/rfqs/{rfq_id}/cancel"): None,
    ("POST", "/requisitions/{req_id}/quotations"): {
        "vendor_id": "{vendor_id}",
        "lines": [{"description": "x", "quantity": "1", "unit_price": "1"}],
    },
    ("POST", "/requisitions/{req_id}/quotations/from-document"): {"document_id": "{document_id}"},
    ("POST", "/quotations/{quotation_id}/lines/{line_id}/map"): {
        "requisition_line_item_id": None,
    },
    ("POST", "/requisitions/{req_id}/select-quotation"): {"quotation_id": "{quotation_id}"},
    ("POST", "/requisitions/{req_id}/convert"): {"version": 1},
    # AI assistance (AI_OPPORTUNITIES_PLAN.md): record access is checked before the switch.
    ("POST", "/ai/invoices/{invoice_id}/line-suggestions"): None,
    ("POST", "/ai/invoices/{invoice_id}/candidates"): None,
    ("POST", "/ai/quotations/{quotation_id}/line-suggestions"): None,
    ("POST", "/ai/suggestions/{suggestion_id}/accept"): {},
    ("POST", "/ai/suggestions/{suggestion_id}/dismiss"): {},
    ("POST", "/ai/exceptions/{exception_id}/summary"): None,
    ("POST", "/ai/exceptions/{exception_id}/polished-message"): None,
    ("POST", "/ai/requisitions/{req_id}/clarity-check"): None,
}


def id_routes() -> set[tuple[str, str]]:
    """Every (METHOD, path) with a path parameter, from the OpenAPI schema.

    The schema is used (not app.routes) because FastAPI nests included routers,
    so walking app.routes can silently find nothing.
    """
    found = set()
    for path, operations in create_app().openapi()["paths"].items():
        if "{" in path:
            for method in operations:
                found.add((method.upper(), path.removeprefix(API)))
    assert found, "route discovery found no parametrized routes; the check would be vacuous"
    return found


def test_every_id_route_is_covered() -> None:
    missing = id_routes() - set(CASES)
    assert not missing, f"Add cross-tenant cases for: {sorted(missing)}"


@pytest.fixture
def foreign_ids(api: TestClient, db: Session) -> dict[str, str]:
    """Create one of everything in organization B, as B's admin."""
    org_b = make_org(db, "Org B")
    admin_b = make_member(db, org_b, Role.ADMIN)
    site_b = make_member(db, org_b, Role.SITE_SUPERVISOR)
    login(api, admin_b)

    def post(path: str, body: dict[str, Any]) -> str:
        r = api.post(f"{API}{path}", json=body)
        assert r.status_code == 201, r.text
        data = r.json()
        return str(data[0]["user_id"] if isinstance(data, list) else data["id"])

    project_id = post("/projects", {"project_code": "B-1", "name": "Secret project"})
    ids = {
        "project_id": project_id,
        "vendor_id": post(
            "/vendors", {"vendor_code": "BV", "legal_name": "B", "display_name": "B"}
        ),
        "material_id": post("/materials", {"sku_or_code": "BM", "name": "B", "default_unit": "ea"}),
        "cost_code_id": post("/cost-codes", {"code": "BC", "name": "B"}),
        "user_id": post(f"/projects/{project_id}/members", {"user_id": str(site_b.id)}),
    }
    pdf = build_pdf(["INVOICE", "Vendor: Secret project supplier"])
    doc = api.post(
        f"{API}/documents",
        files={"file": ("b.pdf", pdf, "application/pdf")},
        data={"document_type": "invoice", "process": "false"},
    )
    assert doc.status_code == 201, doc.text
    ids["document_id"] = doc.json()["document"]["id"]
    ids.update(_foreign_po_and_delivery(db, org_b.id, admin_b.id, ids))
    ids["membership_id"] = next(
        m["membership_id"]
        for m in api.get(f"{API}/organizations/current/members").json()["items"]
        if m["user_id"] == str(site_b.id)
    )
    api.post(f"{API}/auth/logout")
    return ids


def _foreign_po_and_delivery(
    db: Session, org_id: uuid.UUID, user_id: uuid.UUID, ids: dict[str, str]
) -> dict[str, str]:
    """A sent PO with one delivery in org B, inserted directly (B has no approvers)."""
    po = PurchaseOrder(
        organization_id=org_id,
        po_number="PO-B-1",
        project_id=uuid.UUID(ids["project_id"]),
        vendor_id=uuid.UUID(ids["vendor_id"]),
        status=POStatus.SENT,
        sent_revision=1,
        order_date=date(2026, 1, 1),
        currency="USD",
        subtotal=Decimal("10.00"),
        tax_amount=Decimal("0"),
        shipping_amount=Decimal("0"),
        total_amount=Decimal("10.00"),
        created_by_user_id=user_id,
        notes="Secret project PO",
    )
    db.add(po)
    db.flush()
    line = PurchaseOrderLine(
        organization_id=org_id,
        purchase_order_id=po.id,
        line_number=1,
        description="x",
        quantity_ordered=Decimal("10"),
        quantity_cancelled=Decimal("0"),
        unit_of_measure="ea",
        unit_price=Decimal("1"),
        line_total=Decimal("10.00"),
    )
    db.add(line)
    db.flush()
    delivery = DeliveryRecord(
        organization_id=org_id,
        delivery_number="DLV-B-1",
        purchase_order_id=po.id,
        vendor_id=po.vendor_id,
        project_id=po.project_id,
        received_by_user_id=user_id,
        received_at=datetime.now(UTC),
        status=DeliveryStatus.CONFIRMED,
    )
    db.add(delivery)
    db.flush()
    db.add(
        DeliveryLine(
            organization_id=org_id,
            delivery_record_id=delivery.id,
            purchase_order_line_id=line.id,
            quantity_delivered=Decimal("1"),
            quantity_accepted=Decimal("1"),
            quantity_damaged=Decimal("0"),
            quantity_rejected=Decimal("0"),
            unit_of_measure="ea",
        )
    )
    db.flush()
    invoice = Invoice(
        organization_id=org_id,
        invoice_number="SECRET-1",
        invoice_number_normalized="SECRET1",
        vendor_id=po.vendor_id,
        purchase_order_id=po.id,
        project_id=po.project_id,
        received_at=datetime.now(UTC),
        currency="USD",
        total_amount=Decimal("10.00"),
        status=InvoiceStatus.EXCEPTION,
        vendor_name_extracted="Secret project vendor",
    )
    db.add(invoice)
    db.flush()
    exception = WorkException(
        organization_id=org_id,
        entity_type="invoice",
        entity_id=invoice.id,
        exception_type="price_variance",
        fingerprint="x",
        severity=ExceptionSeverity.HIGH,
        title="Secret project exception",
        description="x",
        project_id=po.project_id,
    )
    db.add(exception)
    db.flush()
    ensure_default_policies(db, org_id)
    policy = db.scalars(
        select(ApprovalPolicy).where(ApprovalPolicy.organization_id == org_id)
    ).first()
    assert policy is not None
    request = ApprovalRequest(
        organization_id=org_id,
        entity_type=ApprovalEntity.INVOICE,
        entity_id=invoice.id,
        policy_id=policy.id,
        policy_version=1,
        policy_snapshot_json={"policy_key": "x"},
        amount=Decimal("10.00"),
        currency="USD",
        project_id=po.project_id,
        status=RequestStatus.PENDING,
        current_step=1,
    )
    db.add(request)
    db.flush()
    step = ApprovalStep(
        organization_id=org_id,
        approval_request_id=request.id,
        step_number=1,
        approver_roles_json=["owner"],
    )
    db.add(step)
    note = Notification(
        organization_id=org_id,
        user_id=user_id,
        kind="x",
        title="Secret project",
        body="x",
        dedupe_key="x",
    )
    db.add(note)
    db.flush()
    return {
        "po_id": str(po.id),
        "delivery_id": str(delivery.id),
        "invoice_id": str(invoice.id),
        "exception_id": str(exception.id),
        "request_id": str(request.id),
        "step_id": str(step.id),
        "policy_id": str(policy.id),
        "notification_id": str(note.id),
        **_foreign_sourcing(db, org_id, user_id, po.project_id, po.vendor_id),
    }


def _foreign_sourcing(
    db: Session, org_id: uuid.UUID, user_id: uuid.UUID, project_id: uuid.UUID, vendor_id: uuid.UUID
) -> dict[str, str]:
    req = Requisition(
        organization_id=org_id,
        requisition_number="REQ-B-1",
        project_id=project_id,
        requested_by_user_id=user_id,
        status=RequisitionStatus.SOURCING,
        notes="Secret project",
    )
    db.add(req)
    db.flush()
    rfq = RFQ(
        organization_id=org_id,
        rfq_number="RFQ-B-1",
        requisition_id=req.id,
        subject="Secret project",
        message_body="x",
        created_by_user_id=user_id,
    )
    db.add(rfq)
    db.flush()
    quote = Quotation(
        organization_id=org_id,
        requisition_id=req.id,
        vendor_id=vendor_id,
        currency="USD",
        subtotal=Decimal("1"),
        total_amount=Decimal("1"),
    )
    db.add(quote)
    db.flush()
    line = QuotationLine(
        organization_id=org_id,
        quotation_id=quote.id,
        line_number=1,
        description="x",
        quantity=Decimal("1"),
        unit_price=Decimal("1"),
        line_total=Decimal("1"),
    )
    db.add(line)
    db.flush()
    suggestion = AISuggestion(
        organization_id=org_id,
        feature="line_matching",
        entity_type="quotation",
        entity_id=quote.id,
        target_key=str(line.id),
        source=SuggestionSource.RULES,
        output_json={"line_description": "Secret project"},
    )
    db.add(suggestion)
    db.flush()
    return {
        "suggestion_id": str(suggestion.id),
        "req_id": str(req.id),
        "rfq_id": str(rfq.id),
        "quotation_id": str(quote.id),
        "line_id": str(line.id),
    }


def fill(value: Any, ids: dict[str, str]) -> Any:
    if isinstance(value, str):
        for key, val in ids.items():
            value = value.replace("{" + key + "}", val)
        return value
    if isinstance(value, dict):
        return {k: fill(v, ids) for k, v in value.items()}
    if isinstance(value, list):
        return [fill(v, ids) for v in value]
    return value


@pytest.mark.parametrize(("method", "template"), sorted(CASES))
def test_foreign_records_are_not_found(
    api: TestClient, db: Session, foreign_ids: dict[str, str], method: str, template: str
) -> None:
    org_a = make_org(db, "Org A")
    owner_a = make_member(db, org_a, Role.OWNER)
    login(api, owner_a)
    ids = {**foreign_ids, "own_user_id": str(owner_a.id)}

    body = fill(CASES[(method, template)], ids)
    response = api.request(method, f"{API}{fill(template, ids)}", json=body)

    assert response.status_code == 404, (
        f"{method} {template}: {response.status_code} {response.text}"
    )
    assert "Secret project" not in response.text


def test_random_ids_and_foreign_ids_look_identical(
    api: TestClient, db: Session, foreign_ids: dict[str, str]
) -> None:
    login(api, make_member(db, make_org(db, "Org A"), Role.OWNER))
    foreign = api.get(f"{API}/vendors/{foreign_ids['vendor_id']}")
    random = api.get(f"{API}/vendors/{uuid.uuid4()}")
    assert foreign.status_code == random.status_code == 404
    assert foreign.json()["error"]["message"] == random.json()["error"]["message"]
