from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import Field, StringConstraints, field_validator

from app.core.money import AmountField, UnitDecimalField
from app.core.schemas import LongText, RequestModel, ResponseModel, ShortText
from app.modules.purchase_orders.models import POStatus

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
Unit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
Terms = Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)]


class POLineIn(RequestModel):
    id: uuid.UUID | None = Field(
        default=None, description="Existing line id when revising; omit for new lines"
    )
    material_id: uuid.UUID | None = None
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    quantity_ordered: UnitDecimalField
    unit_of_measure: Unit
    unit_price: UnitDecimalField
    cost_code_id: uuid.UUID | None = None
    expected_delivery_date: date | None = None
    notes: LongText | None = None

    @field_validator("quantity_ordered")
    @classmethod
    def _positive(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("Quantity must be greater than zero")
        return v

    @field_validator("unit_price")
    @classmethod
    def _non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("Unit price cannot be negative")
        return v


class _POHeader(RequestModel):
    expected_delivery_date: date | None = None
    delivery_address: LongText | None = None
    payment_terms: Terms | None = None
    tax_amount: AmountField = Decimal("0")
    shipping_amount: AmountField = Decimal("0")
    notes: LongText | None = None

    @field_validator("tax_amount", "shipping_amount")
    @classmethod
    def _amount_non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("Amount cannot be negative")
        return v


class POCreate(_POHeader):
    project_id: uuid.UUID
    vendor_id: uuid.UUID
    order_date: date | None = None
    lines: list[POLineIn] = Field(min_length=1, max_length=200)


class POUpdate(RequestModel):
    """Draft edits. ``lines`` (if given) replaces all lines."""

    version: int
    project_id: uuid.UUID | None = None
    vendor_id: uuid.UUID | None = None
    order_date: date | None = None
    expected_delivery_date: date | None = None
    delivery_address: LongText | None = None
    payment_terms: Terms | None = None
    tax_amount: AmountField | None = None
    shipping_amount: AmountField | None = None
    notes: LongText | None = None
    lines: list[POLineIn] | None = Field(default=None, min_length=1, max_length=200)


class PORevise(_POHeader):
    """Controlled change after approval: full new content plus a reason."""

    version: int
    reason: Reason
    lines: list[POLineIn] = Field(min_length=1, max_length=200)


class DecisionIn(RequestModel):
    version: int
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class ReasonIn(RequestModel):
    version: int
    reason: Reason


class AcknowledgeIn(RequestModel):
    version: int
    vendor_reference: ShortText | None = None


class VersionIn(RequestModel):
    version: int


class POLineOut(ResponseModel):
    id: uuid.UUID
    line_number: int
    material_id: uuid.UUID | None
    description: str
    quantity_ordered: UnitDecimalField
    quantity_cancelled: UnitDecimalField
    unit_of_measure: str
    unit_price: UnitDecimalField | None  # None: hidden from roles without invoices:read
    line_total: AmountField | None
    cost_code_id: uuid.UUID | None
    expected_delivery_date: date | None
    notes: str | None
    quantity_delivered: UnitDecimalField
    quantity_accepted: UnitDecimalField
    quantity_damaged: UnitDecimalField
    quantity_rejected: UnitDecimalField
    quantity_remaining: UnitDecimalField


class Ref(ResponseModel):
    id: uuid.UUID
    label: str


class ApprovalOut(ResponseModel):
    id: uuid.UUID
    revision: int
    step_index: int | None
    approver_user_id: uuid.UUID
    approver_name: str
    approver_role: str
    decision: str
    comment: str | None
    policy_version: str
    amount_at_decision: AmountField | None
    created_at: datetime


class ApprovalStateOut(ResponseModel):
    policy: dict[str, Any] | None
    remaining_steps: list[list[str]]
    can_approve: bool
    reason: str | None
    approval_request_id: uuid.UUID | None = None


class POVersionOut(ResponseModel):
    revision: int
    change_reason: str
    created_by_user_id: uuid.UUID
    created_at: datetime
    snapshot_json: dict[str, Any]


class POSummaryOut(ResponseModel):
    id: uuid.UUID
    po_number: str
    status: POStatus
    project: Ref
    vendor: Ref
    order_date: date
    expected_delivery_date: date | None
    currency: str
    total_amount: AmountField | None  # None: hidden from roles without invoices:read
    revision: int
    version: int
    created_at: datetime


class PODetailOut(POSummaryOut):
    delivery_address: str | None
    payment_terms: str | None
    notes: str | None
    subtotal: AmountField | None
    tax_amount: AmountField | None
    shipping_amount: AmountField | None
    sent_revision: int | None
    vendor_reference: str | None
    status_reason: str | None
    submitted_at: datetime | None
    approved_at: datetime | None
    sent_at: datetime | None
    acknowledged_at: datetime | None
    closed_at: datetime | None
    cancelled_at: datetime | None
    created_by_user_id: uuid.UUID
    lines: list[POLineOut]
    approvals: list[ApprovalOut]
    approval_state: ApprovalStateOut
    versions: list[POVersionOut]
    can_receive: bool
