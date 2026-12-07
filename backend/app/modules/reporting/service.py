"""Reports (Phase 9). Every figure is a tenant-scoped database query; nothing is estimated.

Definitions (also in docs/REPORTING.md):
* Committed cost: approved-or-later PO lines (ordered minus cancelled, at PO price).
* Approved spend: invoice lines on approved / ready-for-export / exported invoices.
* Pending spend: invoice lines on invoices still matching, in exception or awaiting approval.
* Exposure: the greater of committed and approved spend, per project and cost code.
* AP aging: approved liabilities by days past due. Payments are not tracked here, so an exported
  bill stays in aging (toggle ``include_exported``) until payment tracking exists.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, Integer, cast, func, select, true
from sqlalchemy.orm import Session

from app.core.errors import PermissionDeniedError
from app.core.money import quantize_amount
from app.core.permissions import Permission
from app.core.tenancy import OrgContext
from app.modules.accounting.models import IntegrationSyncEvent, SyncStatus
from app.modules.approvals.models import ApprovalEntity, ApprovalRequest, RequestStatus
from app.modules.audit.models import AuditLog
from app.modules.cost_codes.models import CostCode
from app.modules.documents.models import Document, DocumentExtraction
from app.modules.exceptions.models import OPEN_STATUSES, WorkException
from app.modules.invoices.models import Invoice, InvoiceLine, InvoiceStatus
from app.modules.organizations.models import Organization
from app.modules.projects import service as project_service
from app.modules.projects.models import Project
from app.modules.purchase_orders import service as po_service
from app.modules.purchase_orders.models import POStatus, PurchaseOrder, PurchaseOrderLine
from app.modules.receiving.models import COUNTED_STATUSES, DeliveryLine, DeliveryRecord
from app.modules.reporting import calc
from app.modules.requisitions.models import Requisition
from app.modules.users.models import User
from app.modules.vendors.models import Vendor

ZERO = Decimal("0")
IS = InvoiceStatus
APPROVED_SPEND = (IS.APPROVED, IS.READY_FOR_EXPORT, IS.EXPORTED)
PENDING_SPEND = (IS.MATCHING, IS.EXCEPTION, IS.PENDING_APPROVAL)
IN_PROCESS = (
    IS.RECEIVED,
    IS.EXTRACTING,
    IS.NEEDS_REVIEW,
    IS.MATCHING,
    IS.EXCEPTION,
    IS.PENDING_APPROVAL,
)
AWAITING_REVIEW = (IS.RECEIVED, IS.EXTRACTING, IS.NEEDS_REVIEW, IS.MATCHING)
COMMITTED_PO = (
    POStatus.APPROVED,
    POStatus.SENT,
    POStatus.ACKNOWLEDGED,
    POStatus.PARTIALLY_RECEIVED,
    POStatus.FULLY_RECEIVED,
    POStatus.CLOSED,
)
OPEN_PO = (POStatus.APPROVED, POStatus.SENT, POStatus.ACKNOWLEDGED, POStatus.PARTIALLY_RECEIVED)
VARIANCE_TYPES = ("price_variance", "quantity_variance")
VENDOR_MIN_DELIVERIES = 3


def require_org_wide(ctx: OrgContext) -> None:
    if ctx.is_project_scoped:
        raise PermissionDeniedError(
            "This report covers the whole organization; it is not available to project-scoped roles"
        )


def _in_scope(ctx: OrgContext, column: Any) -> ColumnElement[bool]:
    return column.in_(ctx.project_ids) if ctx.is_project_scoped else true()


def _zone(db: Session, ctx: OrgContext) -> ZoneInfo:
    org = db.get_one(Organization, ctx.organization_id)
    try:
        return ZoneInfo(org.timezone or "UTC")
    except (ValueError, KeyError):
        return ZoneInfo("UTC")


def _today(db: Session, ctx: OrgContext) -> date:
    return datetime.now(_zone(db, ctx)).date()


def _month_start_utc(db: Session, ctx: OrgContext) -> datetime:
    org = db.get_one(Organization, ctx.organization_id)
    tz = ZoneInfo(org.timezone or "UTC")
    local = datetime.now(tz)
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


# --- AP aging -----------------------------------------------------------------------------------


@dataclass
class AgingRow:
    vendor_id: uuid.UUID | None
    vendor_name: str
    buckets: dict[str, Decimal] = field(default_factory=calc.empty_buckets)
    approved_total: Decimal = ZERO
    in_process_total: Decimal = ZERO
    invoice_count: int = 0


@dataclass
class AgingReport:
    as_of: date
    include_exported: bool
    rows: list[AgingRow]
    totals: AgingRow
    invoice_ids: list[uuid.UUID]


def ap_aging(
    db: Session, ctx: OrgContext, as_of: date | None = None, include_exported: bool = True
) -> AgingReport:
    as_of = as_of or _today(db, ctx)
    statuses = APPROVED_SPEND if include_exported else (IS.APPROVED, IS.READY_FOR_EXPORT)
    stmt = (
        select(Invoice, Vendor.display_name)
        .outerjoin(
            Vendor,
            (Vendor.organization_id == Invoice.organization_id) & (Vendor.id == Invoice.vendor_id),
        )
        .where(
            Invoice.organization_id == ctx.organization_id,
            Invoice.status.in_(statuses + IN_PROCESS),
            _in_scope(ctx, Invoice.project_id),
        )
    )
    rows: dict[uuid.UUID | None, AgingRow] = {}
    totals = AgingRow(None, "Total")
    ids: list[uuid.UUID] = []
    for inv, vendor_name in db.execute(stmt).all():
        row = rows.setdefault(
            inv.vendor_id, AgingRow(inv.vendor_id, vendor_name or "Unrecognised vendor")
        )
        outstanding = inv.total_amount - inv.amount_paid
        if inv.status in IN_PROCESS:
            row.in_process_total += outstanding
            totals.in_process_total += outstanding
            continue
        if outstanding <= ZERO:
            continue
        bucket = calc.aging_bucket(inv.due_date, as_of)
        for r in (row, totals):
            r.buckets[bucket] += outstanding
            r.approved_total += outstanding
            r.invoice_count += 1
        ids.append(inv.id)
    ordered = sorted(rows.values(), key=lambda r: (-r.approved_total, r.vendor_name))
    return AgingReport(as_of, include_exported, ordered, totals, ids)


# --- Project spend vs budget --------------------------------------------------------------------


@dataclass
class SpendRow:
    project_id: uuid.UUID
    project_code: str
    project_name: str
    cost_code_id: uuid.UUID | None
    cost_code: str
    cost_code_name: str
    budget: Decimal = ZERO
    committed: Decimal = ZERO
    invoiced_approved: Decimal = ZERO
    invoiced_pending: Decimal = ZERO

    @property
    def exposure(self) -> Decimal:
        return max(self.committed, self.invoiced_approved)

    @property
    def remaining(self) -> Decimal:
        return self.budget - self.exposure

    @property
    def percent_used(self) -> Decimal | None:
        return calc.pct(self.exposure, self.budget)

    @property
    def over_budget(self) -> bool:
        return self.exposure > self.budget


UNCODED = "(uncoded)"
HEADER_CHARGES = "(tax, shipping, discounts)"


def project_spend(
    db: Session, ctx: OrgContext, project_id: uuid.UUID | None = None
) -> list[SpendRow]:
    org = ctx.organization_id
    projects = {
        p.id: p
        for p in db.scalars(
            select(Project).where(
                Project.organization_id == org,
                _in_scope(ctx, Project.id),
                Project.id == project_id if project_id else true(),
            )
        )
    }
    if not projects:
        return []
    codes = {c.id: c for c in db.scalars(select(CostCode).where(CostCode.organization_id == org))}
    rows: dict[tuple[uuid.UUID, uuid.UUID | None, str], SpendRow] = {}

    def row(pid: uuid.UUID, cid: uuid.UUID | None, special: str | None = None) -> SpendRow:
        key = (pid, cid, special or "")
        if key not in rows:
            p = projects[pid]
            c = codes.get(cid) if cid else None
            rows[key] = SpendRow(
                p.id,
                p.project_code,
                p.name,
                cid,
                c.code if c else (special or UNCODED),
                c.name if c else "",
            )
        return rows[key]

    # Budgets: the revision in force today per (project, cost code), the same rule as the
    # project budget page (latest effective date, then version; PROC-06). History is untouched.
    today = _today(db, ctx)
    latest = project_service.effective_budgets(db, org, projects, today)
    for (pid, cid), b in latest.items():
        row(pid, cid).budget += b.budget_amount

    # Committed: PO lines on approved-or-later POs.
    for pl, po_project in db.execute(
        select(PurchaseOrderLine, PurchaseOrder.project_id)
        .join(
            PurchaseOrder,
            (PurchaseOrder.organization_id == PurchaseOrderLine.organization_id)
            & (PurchaseOrder.id == PurchaseOrderLine.purchase_order_id),
        )
        .where(
            PurchaseOrderLine.organization_id == org,
            PurchaseOrder.status.in_(COMMITTED_PO),
            PurchaseOrder.project_id.in_(projects),
        )
    ).all():
        amount = (
            pl.line_total
            if pl.quantity_cancelled == ZERO
            else quantize_amount((pl.quantity_ordered - pl.quantity_cancelled) * pl.unit_price)
        )
        row(po_project, pl.cost_code_id).committed += amount

    # Invoiced: line totals by coded cost code (invoice line, else its PO line).
    inv_project = func.coalesce(Invoice.project_id, PurchaseOrder.project_id)
    for il, status, pid, po_line_code in db.execute(
        select(InvoiceLine, Invoice.status, inv_project, PurchaseOrderLine.cost_code_id)
        .join(
            Invoice,
            (Invoice.organization_id == InvoiceLine.organization_id)
            & (Invoice.id == InvoiceLine.invoice_id),
        )
        .outerjoin(
            PurchaseOrder,
            (PurchaseOrder.organization_id == Invoice.organization_id)
            & (PurchaseOrder.id == Invoice.purchase_order_id),
        )
        .outerjoin(
            PurchaseOrderLine,
            (PurchaseOrderLine.organization_id == InvoiceLine.organization_id)
            & (PurchaseOrderLine.id == InvoiceLine.purchase_order_line_id),
        )
        .where(
            InvoiceLine.organization_id == org,
            Invoice.status.in_(APPROVED_SPEND + PENDING_SPEND),
            inv_project.in_(projects),
        )
    ).all():
        r = row(pid, il.cost_code_id or po_line_code)
        if status in APPROVED_SPEND:
            r.invoiced_approved += il.line_total
        else:
            r.invoiced_pending += il.line_total

    # Header charges are not coded to a cost code; show them so totals reconcile.
    for inv, pid in db.execute(
        select(Invoice, inv_project)
        .outerjoin(
            PurchaseOrder,
            (PurchaseOrder.organization_id == Invoice.organization_id)
            & (PurchaseOrder.id == Invoice.purchase_order_id),
        )
        .where(
            Invoice.organization_id == org,
            Invoice.status.in_(APPROVED_SPEND + PENDING_SPEND),
            inv_project.in_(projects),
        )
    ).all():
        extra = inv.tax_amount + inv.shipping_amount - inv.discount_amount
        if extra != ZERO:
            r = row(pid, None, HEADER_CHARGES)
            if inv.status in APPROVED_SPEND:
                r.invoiced_approved += extra
            else:
                r.invoiced_pending += extra

    return sorted(rows.values(), key=lambda r: (r.project_code, r.cost_code))


@dataclass
class ProjectTotal:
    project_id: uuid.UUID
    project_code: str
    project_name: str
    budget: Decimal
    committed: Decimal
    invoiced_approved: Decimal
    invoiced_pending: Decimal
    exposure: Decimal
    percent_used: Decimal | None
    over_budget_lines: int


def project_totals(rows: Iterable[SpendRow]) -> list[ProjectTotal]:
    grouped: dict[uuid.UUID, list[SpendRow]] = defaultdict(list)
    for r in rows:
        grouped[r.project_id].append(r)
    out = []
    for lines in grouped.values():
        budget = calc.total([r.budget for r in lines])
        exposure = calc.total([r.exposure for r in lines])
        out.append(
            ProjectTotal(
                lines[0].project_id,
                lines[0].project_code,
                lines[0].project_name,
                budget,
                calc.total([r.committed for r in lines]),
                calc.total([r.invoiced_approved for r in lines]),
                calc.total([r.invoiced_pending for r in lines]),
                exposure,
                calc.pct(exposure, budget),
                sum(1 for r in lines if r.over_budget and r.budget > ZERO),
            )
        )
    return sorted(out, key=lambda t: t.project_code)


# --- PO fulfillment -----------------------------------------------------------------------------


@dataclass
class FulfillmentRow:
    purchase_order_id: uuid.UUID
    po_number: str
    status: str
    vendor_name: str
    project_code: str
    expected_delivery_date: date | None
    ordered_amount: Decimal
    received_value: Decimal
    invoiced_amount: Decimal  # approved / ready for export / exported invoices
    invoiced_pending_amount: Decimal  # matching, in exception or awaiting approval
    # Quantities are only summed when every line uses the same unit; otherwise None (REP-02).
    unit_of_measure: str | None
    mixed_units: bool
    quantity_open: Decimal | None
    quantity_accepted: Decimal | None
    quantity_remaining: Decimal | None
    percent_received: Decimal | None  # by value: received value / ordered line value
    overdue: bool
    deliveries: int


def po_fulfillment(db: Session, ctx: OrgContext, open_only: bool = True) -> list[FulfillmentRow]:
    org = ctx.organization_id
    statuses = OPEN_PO if open_only else COMMITTED_PO
    pos = list(
        db.execute(
            select(PurchaseOrder, Vendor.display_name, Project.project_code)
            .join(
                Vendor,
                (Vendor.organization_id == PurchaseOrder.organization_id)
                & (Vendor.id == PurchaseOrder.vendor_id),
            )
            .join(
                Project,
                (Project.organization_id == PurchaseOrder.organization_id)
                & (Project.id == PurchaseOrder.project_id),
            )
            .where(
                PurchaseOrder.organization_id == org,
                PurchaseOrder.status.in_(statuses),
                _in_scope(ctx, PurchaseOrder.project_id),
            )
            .order_by(PurchaseOrder.po_number)
        ).all()
    )
    po_ids = [po.id for po, _, _ in pos]

    def invoiced_in(statuses: tuple[InvoiceStatus, ...]) -> dict[uuid.UUID, Decimal]:
        return {
            po_id: total or ZERO
            for po_id, total in db.execute(
                select(Invoice.purchase_order_id, func.sum(Invoice.total_amount))
                .where(
                    Invoice.organization_id == org,
                    Invoice.purchase_order_id.in_(po_ids),
                    Invoice.status.in_(statuses),
                )
                .group_by(Invoice.purchase_order_id)
            ).all()
            if po_id is not None
        }

    invoiced = invoiced_in(APPROVED_SPEND)
    invoiced_pending = invoiced_in(PENDING_SPEND)
    deliveries = dict(
        db.execute(
            select(DeliveryRecord.purchase_order_id, func.count(DeliveryRecord.id))
            .where(
                DeliveryRecord.organization_id == org,
                DeliveryRecord.purchase_order_id.in_(po_ids),
                DeliveryRecord.status.in_(COUNTED_STATUSES),
            )
            .group_by(DeliveryRecord.purchase_order_id)
        ).all()
    )
    today = _today(db, ctx)
    out: list[FulfillmentRow] = []
    for po, vendor_name, project_code in pos:
        lines = po_service.lines_of(db, po)
        receipts = po_service.receipts_for(db, po, lines)
        open_qty = accepted = value = ordered_value = ZERO
        any_remaining = False
        units = {(ln.unit_of_measure or "").strip().lower() for ln in lines}
        for ln in lines:
            rc = receipts[ln.id]
            counted = min(rc.accepted, rc.open_quantity)
            open_qty += rc.open_quantity
            accepted += counted
            value += counted * ln.unit_price
            ordered_value += rc.open_quantity * ln.unit_price
            any_remaining = any_remaining or rc.open_quantity > counted
        mixed = len(units) > 1
        remaining = max(ZERO, open_qty - accepted)
        out.append(
            FulfillmentRow(
                po.id,
                po.po_number,
                po.status.value,
                vendor_name,
                project_code,
                po.expected_delivery_date,
                po.total_amount,
                quantize_amount(value),
                quantize_amount(invoiced.get(po.id) or ZERO),
                quantize_amount(invoiced_pending.get(po.id) or ZERO),
                None if mixed else (lines[0].unit_of_measure if lines else None),
                mixed,
                None if mixed else _qty(open_qty),
                None if mixed else _qty(accepted),
                None if mixed else _qty(remaining),
                calc.pct(value, ordered_value),
                bool(
                    po.expected_delivery_date
                    and po.expected_delivery_date < today
                    and any_remaining
                    and po.status in OPEN_PO
                ),
                deliveries.get(po.id, 0),
            )
        )
    return sorted(
        out, key=lambda r: (not r.overdue, r.expected_delivery_date or date.max, r.po_number)
    )


def _qty(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.0001"))


# --- Vendor performance -------------------------------------------------------------------------


@dataclass
class VendorRow:
    vendor_id: uuid.UUID
    vendor_code: str
    vendor_name: str
    purchase_orders: int = 0
    deliveries: int = 0
    deliveries_evaluable: int = 0
    deliveries_on_time: int = 0
    quantity_delivered: Decimal = ZERO
    quantity_damaged_or_rejected: Decimal = ZERO
    invoices: int = 0
    invoices_with_variance: int = 0

    @property
    def on_time(self) -> calc.Rate:
        return calc.Rate(self.deliveries_on_time, self.deliveries_evaluable, VENDOR_MIN_DELIVERIES)

    @property
    def sufficient_data(self) -> bool:
        return self.deliveries >= VENDOR_MIN_DELIVERIES

    @property
    def damage_reject_percent(self) -> Decimal | None:
        if not self.sufficient_data:
            return None
        return calc.pct(self.quantity_damaged_or_rejected, self.quantity_delivered)

    @property
    def variance_rate(self) -> calc.Rate:
        return calc.Rate(self.invoices_with_variance, self.invoices, VENDOR_MIN_DELIVERIES)


def vendor_performance(db: Session, ctx: OrgContext) -> list[VendorRow]:
    require_org_wide(ctx)
    org = ctx.organization_id
    vendors = {
        v.id: VendorRow(v.id, v.vendor_code, v.display_name)
        for v in db.scalars(select(Vendor).where(Vendor.organization_id == org))
    }
    for vid, n in db.execute(
        select(PurchaseOrder.vendor_id, func.count(PurchaseOrder.id))
        .where(PurchaseOrder.organization_id == org, PurchaseOrder.status.in_(COMMITTED_PO))
        .group_by(PurchaseOrder.vendor_id)
    ).all():
        vendors[vid].purchase_orders = n
    tz = _zone(db, ctx)
    for d, expected in db.execute(
        select(DeliveryRecord, PurchaseOrder.expected_delivery_date)
        .join(
            PurchaseOrder,
            (PurchaseOrder.organization_id == DeliveryRecord.organization_id)
            & (PurchaseOrder.id == DeliveryRecord.purchase_order_id),
        )
        .where(DeliveryRecord.organization_id == org, DeliveryRecord.status.in_(COUNTED_STATUSES))
    ).all():
        v = vendors[d.vendor_id]
        v.deliveries += 1
        if expected is not None:
            v.deliveries_evaluable += 1
            # The organization's calendar date of receipt, not the UTC date (REP-01).
            v.deliveries_on_time += int(d.received_at.astimezone(tz).date() <= expected)
    for vid, delivered, bad in db.execute(
        select(
            DeliveryRecord.vendor_id,
            func.sum(DeliveryLine.quantity_delivered),
            func.sum(DeliveryLine.quantity_damaged + DeliveryLine.quantity_rejected),
        )
        .join(
            DeliveryRecord,
            (DeliveryRecord.organization_id == DeliveryLine.organization_id)
            & (DeliveryRecord.id == DeliveryLine.delivery_record_id),
        )
        .where(DeliveryLine.organization_id == org, DeliveryRecord.status.in_(COUNTED_STATUSES))
        .group_by(DeliveryRecord.vendor_id)
    ).all():
        vendors[vid].quantity_delivered = delivered or ZERO
        vendors[vid].quantity_damaged_or_rejected = bad or ZERO
    variance_invoices = set(
        db.scalars(
            select(WorkException.entity_id).where(
                WorkException.organization_id == org,
                WorkException.entity_type == "invoice",
                WorkException.exception_type.in_(VARIANCE_TYPES),
            )
        )
    )
    for inv_id, inv_vendor in db.execute(
        select(Invoice.id, Invoice.vendor_id).where(
            Invoice.organization_id == org,
            Invoice.vendor_id.is_not(None),
            Invoice.status.not_in((IS.VOID,)),
        )
    ).all():
        if inv_vendor is None:
            continue
        vendors[inv_vendor].invoices += 1
        vendors[inv_vendor].invoices_with_variance += int(inv_id in variance_invoices)
    active = [v for v in vendors.values() if v.purchase_orders or v.deliveries or v.invoices]
    return sorted(active, key=lambda v: (-v.deliveries, v.vendor_code))


# --- Processing performance ---------------------------------------------------------------------


@dataclass
class Performance:
    window_days: int
    since: datetime
    invoices_received: int
    exception_rate: calc.Rate
    touchless_rate: calc.Rate
    receipt_to_approval: calc.Durations
    approval_to_export: calc.Durations
    approval_decision_time: calc.Durations
    requisition_to_po: calc.Durations
    approvals_pending_by_age: dict[str, int]
    approvals_overdue: int
    exceptions_by_type: list[dict[str, Any]]
    throughput: list[dict[str, Any]]
    documents_by_status: dict[str, int]
    extractions_by_provider: dict[str, int]
    ai_calls: int
    ai_prompt_tokens: int
    ai_completion_tokens: int
    extraction_review_rate: calc.Rate
    ai_by_feature: list[dict[str, Any]] = field(default_factory=list)


def ai_feature_usage(db: Session, org: uuid.UUID, since: datetime) -> list[dict[str, Any]]:
    """Suggestions by feature (AI_OPPORTUNITIES_PLAN.md §3.6): how many were made, by which
    tier (rules / alias / AI), how many people accepted, and the tokens used."""
    from app.modules.ai_assist.features import FEATURES, FREE_PROVIDERS
    from app.modules.ai_assist.models import AISuggestion

    rows = db.execute(
        select(
            AISuggestion.feature,
            AISuggestion.source,
            AISuggestion.status,
            AISuggestion.provider,
            func.count(AISuggestion.id),
            func.coalesce(func.sum(AISuggestion.prompt_tokens), 0),
            func.coalesce(func.sum(AISuggestion.completion_tokens), 0),
        )
        .where(AISuggestion.organization_id == org, AISuggestion.created_at >= since)
        .group_by(
            AISuggestion.feature, AISuggestion.source, AISuggestion.status, AISuggestion.provider
        )
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for feature, source, status, provider, n, prompt, completion in rows:
        f = out.setdefault(
            feature,
            {
                "feature": feature,
                "label": FEATURES.get(feature, feature),
                "suggestions": 0,
                "by_source": {"rules": 0, "alias": 0, "ai": 0},
                "accepted": 0,
                "rejected": 0,
                "expired": 0,
                "paid_calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
            },
        )
        f["suggestions"] += n
        f["by_source"][source.value] = f["by_source"].get(source.value, 0) + n
        if status.value in ("accepted", "rejected", "expired"):
            f[status.value] += n
        if source.value == "ai" and provider not in FREE_PROVIDERS:
            f["paid_calls"] += n
        f["prompt_tokens"] += int(prompt)
        f["completion_tokens"] += int(completion)
    for f in out.values():
        decided = f["accepted"] + f["rejected"]
        # Same small-sample rule as every other rate: None until MIN_SAMPLE decisions.
        rate = calc.Rate(f["accepted"], decided).percent
        f["acceptance_percent"] = str(rate) if rate is not None else None
    return sorted(out.values(), key=lambda f: f["feature"])


def processing_performance(db: Session, ctx: OrgContext, days: int = 90) -> Performance:
    require_org_wide(ctx)
    org = ctx.organization_id
    now = datetime.now(UTC)
    since = now - timedelta(days=days)

    received = list(
        db.execute(
            select(Invoice.id, Invoice.received_at, Invoice.status).where(
                Invoice.organization_id == org, Invoice.received_at >= since
            )
        ).all()
    )
    received_ids = {r[0] for r in received}
    with_exception = set(
        db.scalars(
            select(WorkException.entity_id).where(
                WorkException.organization_id == org,
                WorkException.entity_type == "invoice",
                WorkException.entity_id.in_(received_ids),
            )
        )
    )
    approved_states = set(APPROVED_SPEND)
    finished = [r for r in received if r[2] in approved_states]
    touchless = [r for r in finished if r[0] not in with_exception]

    approved_requests = list(
        db.execute(
            select(
                ApprovalRequest.entity_id, ApprovalRequest.created_at, ApprovalRequest.completed_at
            ).where(
                ApprovalRequest.organization_id == org,
                ApprovalRequest.entity_type == ApprovalEntity.INVOICE,
                ApprovalRequest.status == RequestStatus.APPROVED,
                ApprovalRequest.completed_at >= since,
            )
        ).all()
    )
    received_at = dict(
        db.execute(
            select(Invoice.id, Invoice.received_at).where(
                Invoice.organization_id == org,
                Invoice.id.in_([r[0] for r in approved_requests]),
            )
        ).all()
    )
    approved_at = {r[0]: r[2] for r in approved_requests if r[2]}
    exported = list(
        db.execute(
            select(IntegrationSyncEvent.entity_id, IntegrationSyncEvent.confirmed_at).where(
                IntegrationSyncEvent.organization_id == org,
                IntegrationSyncEvent.status == SyncStatus.CONFIRMED,
                IntegrationSyncEvent.confirmed_at >= since,
            )
        ).all()
    )
    decisions = list(
        db.execute(
            select(ApprovalRequest.created_at, ApprovalRequest.completed_at).where(
                ApprovalRequest.organization_id == org,
                ApprovalRequest.completed_at >= since,
                ApprovalRequest.status.in_((RequestStatus.APPROVED, RequestStatus.REJECTED)),
            )
        ).all()
    )
    pending = list(
        db.execute(
            select(ApprovalRequest.created_at, ApprovalRequest.due_at).where(
                ApprovalRequest.organization_id == org,
                ApprovalRequest.status == RequestStatus.PENDING,
            )
        ).all()
    )
    by_age = dict.fromkeys(calc.AGE_BUCKETS, 0)
    for created, _due in pending:
        by_age[calc.age_bucket_hours((now - created).total_seconds() / 3600)] += 1
    conversions = list(
        db.execute(
            select(Requisition.created_at, AuditLog.created_at)
            .join(
                AuditLog,
                (AuditLog.organization_id == Requisition.organization_id)
                & (AuditLog.entity_id == Requisition.id)
                & (AuditLog.action == "requisition.converted"),
            )
            .where(Requisition.organization_id == org, AuditLog.created_at >= since)
        ).all()
    )

    exc_rows = list(
        db.execute(
            select(
                WorkException.exception_type,
                WorkException.status,
                WorkException.created_at,
                WorkException.resolved_at,
            ).where(WorkException.organization_id == org, WorkException.created_at >= since)
        ).all()
    )
    by_type: dict[str, dict[str, Any]] = {}
    resolve_pairs: dict[str, list[tuple[datetime, datetime]]] = defaultdict(list)
    for etype, status, created, resolved in exc_rows:
        t = by_type.setdefault(etype, {"exception_type": etype, "raised": 0, "open": 0})
        t["raised"] += 1
        t["open"] += int(status in OPEN_STATUSES)
        if resolved:
            resolve_pairs[etype].append((created, resolved))
    for etype, t in by_type.items():
        d = calc.durations(resolve_pairs[etype], min_sample=1)
        t["median_hours_to_resolve"] = d.median_hours

    weeks: dict[str, dict[str, Any]] = {}
    tz = _zone(db, ctx)

    def bump(when: datetime | None, key: str) -> None:
        if when is None:
            return
        week = calc.iso_week(when.astimezone(tz))  # organization calendar week (REP-05)
        w = weeks.setdefault(
            week,
            {
                "week": week,
                "invoices_received": 0,
                "invoices_approved": 0,
                "invoices_exported": 0,
                "documents_uploaded": 0,
            },
        )
        w[key] += 1

    for _id, rcv, _s in received:
        bump(rcv, "invoices_received")
    for when in approved_at.values():
        bump(when, "invoices_approved")
    for _id, exported_at in exported:
        bump(exported_at, "invoices_exported")
    docs = list(
        db.execute(
            select(Document.created_at, Document.processing_status).where(
                Document.organization_id == org, Document.created_at >= since
            )
        ).all()
    )
    docs_by_status: dict[str, int] = defaultdict(int)
    for created, doc_status in docs:
        bump(created, "documents_uploaded")
        docs_by_status[doc_status.value] += 1

    extractions = list(
        db.execute(
            select(
                DocumentExtraction.provider,
                func.count(DocumentExtraction.id),
                func.coalesce(
                    func.sum(
                        cast(DocumentExtraction.token_usage_json["prompt_tokens"].astext, Integer)
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        cast(
                            DocumentExtraction.token_usage_json["completion_tokens"].astext, Integer
                        )
                    ),
                    0,
                ),
                func.count(DocumentExtraction.id).filter(
                    func.jsonb_array_length(DocumentExtraction.review_reasons_json) > 0
                ),
            )
            .where(
                DocumentExtraction.organization_id == org, DocumentExtraction.created_at >= since
            )
            .group_by(DocumentExtraction.provider)
        ).all()
    )
    machine = [e for e in extractions if e[0] != "human_review"]
    ai_features = ai_feature_usage(db, org, since)

    return Performance(
        window_days=days,
        since=since,
        invoices_received=len(received),
        exception_rate=calc.Rate(len(with_exception), len(received)),
        touchless_rate=calc.Rate(len(touchless), len(finished)),
        receipt_to_approval=calc.durations(
            (received_at[i], t) for i, t in approved_at.items() if i in received_at
        ),
        approval_to_export=calc.durations(
            (approved_at[i], t) for i, t in exported if i in approved_at and t
        ),
        approval_decision_time=calc.durations((c, d) for c, d in decisions if d),
        requisition_to_po=calc.durations(conversions),
        approvals_pending_by_age=by_age,
        approvals_overdue=sum(1 for _c, due in pending if due and due < now),
        exceptions_by_type=sorted(by_type.values(), key=lambda t: -t["raised"]),
        throughput=[weeks[k] for k in sorted(weeks)],
        documents_by_status=dict(docs_by_status),
        extractions_by_provider={e[0]: e[1] for e in extractions},
        ai_calls=sum(e[1] for e in extractions if e[0] == "openai")
        + sum(f["paid_calls"] for f in ai_features),
        ai_prompt_tokens=sum(int(e[2]) for e in extractions)
        + sum(f["prompt_tokens"] for f in ai_features),
        ai_completion_tokens=sum(int(e[3]) for e in extractions)
        + sum(f["completion_tokens"] for f in ai_features),
        extraction_review_rate=calc.Rate(sum(e[4] for e in machine), sum(e[1] for e in machine)),
        ai_by_feature=ai_features,
    )


# --- Dashboard ----------------------------------------------------------------------------------


def invoice_counts(db: Session, ctx: OrgContext) -> dict[str, int]:
    org = ctx.organization_id
    scope = _in_scope(ctx, Invoice.project_id)
    month = _month_start_utc(db, ctx)
    by_status = dict(
        db.execute(
            select(Invoice.status, func.count(Invoice.id))
            .where(Invoice.organization_id == org, scope)
            .group_by(Invoice.status)
        ).all()
    )
    received_month = db.scalar(
        select(func.count(Invoice.id)).where(
            Invoice.organization_id == org, scope, Invoice.received_at >= month
        )
    )
    exported_month = db.scalar(
        select(func.count(IntegrationSyncEvent.id))
        .join(
            Invoice,
            (Invoice.organization_id == IntegrationSyncEvent.organization_id)
            & (Invoice.id == IntegrationSyncEvent.entity_id),
        )
        .where(
            IntegrationSyncEvent.organization_id == org,
            IntegrationSyncEvent.status == SyncStatus.CONFIRMED,
            IntegrationSyncEvent.confirmed_at >= month,
            scope,
        )
    )
    return {
        "received_this_month": int(received_month or 0),
        "awaiting_review": sum(by_status.get(s, 0) for s in AWAITING_REVIEW),
        "in_exception": by_status.get(IS.EXCEPTION, 0),
        "awaiting_approval": by_status.get(IS.PENDING_APPROVAL, 0),
        "ready_to_export": by_status.get(IS.APPROVED, 0) + by_status.get(IS.READY_FOR_EXPORT, 0),
        "exported_this_month": int(exported_month or 0),
    }


def exceptions_by_severity(db: Session, ctx: OrgContext) -> dict[str, int]:
    rows = db.execute(
        select(WorkException.severity, func.count(WorkException.id))
        .where(
            WorkException.organization_id == ctx.organization_id,
            WorkException.status.in_(OPEN_STATUSES),
            _in_scope(ctx, WorkException.project_id),
        )
        .group_by(WorkException.severity)
    ).all()
    return {s.value: n for s, n in rows}


def purchasing_counts(db: Session, ctx: OrgContext) -> dict[str, int]:
    org = ctx.organization_id
    scope = _in_scope(ctx, PurchaseOrder.project_id)
    base = select(func.count(PurchaseOrder.id)).where(PurchaseOrder.organization_id == org, scope)
    today = _today(db, ctx)
    return {
        "open_purchase_orders": int(db.scalar(base.where(PurchaseOrder.status.in_(OPEN_PO))) or 0),
        "partially_received": int(
            db.scalar(base.where(PurchaseOrder.status == POStatus.PARTIALLY_RECEIVED)) or 0
        ),
        "overdue_deliveries": int(
            db.scalar(
                base.where(
                    PurchaseOrder.status.in_(OPEN_PO),
                    PurchaseOrder.expected_delivery_date < today,
                )
            )
            or 0
        ),
        "awaiting_po_approval": int(
            db.scalar(base.where(PurchaseOrder.status == POStatus.PENDING_APPROVAL)) or 0
        ),
    }


def recent_activity(db: Session, ctx: OrgContext, limit: int = 10) -> list[dict[str, Any]]:
    rows = db.execute(
        select(AuditLog, User.full_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.organization_id == ctx.organization_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    ).all()
    return [
        {
            "action": a.action,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "actor_type": a.actor_type.value if hasattr(a.actor_type, "value") else a.actor_type,
            "actor_name": name,
            "created_at": a.created_at,
        }
        for a, name in rows
    ]


def can_read_reports(ctx: OrgContext) -> bool:
    return ctx.can(Permission.REPORTS_READ)


# --- Operations ---------------------------------------------------------------------------------


def operations(db: Session, ctx: OrgContext) -> dict[str, Any]:
    from app.modules.accounting.models import ACTIVE_SYNC_STATUSES
    from app.modules.documents.models import ProcessingStatus
    from app.workers.models import Job, JobStatus
    from app.workers.queue import STALE_LOCK_AFTER

    org = ctx.organization_id
    now = datetime.now(UTC)
    by_status: dict[str, dict[str, int]] = defaultdict(dict)
    for job_type, status, n in db.execute(
        select(Job.job_type, Job.status, func.count(Job.id))
        .where(Job.organization_id == org)
        .group_by(Job.job_type, Job.status)
    ).all():
        by_status[job_type][status.value] = n
    oldest = db.scalar(
        select(func.min(Job.run_after)).where(
            Job.organization_id == org, Job.status == JobStatus.QUEUED, Job.run_after <= now
        )
    )
    failures = db.scalars(
        select(Job)
        .where(Job.organization_id == org, Job.status == JobStatus.FAILED)
        .order_by(Job.updated_at.desc())
        .limit(20)
    ).all()
    return {
        "jobs_by_status": dict(by_status),
        "oldest_queued_minutes": (
            Decimal(str(round((now - oldest).total_seconds() / 60, 1))) if oldest else None
        ),
        "stuck_running": int(
            db.scalar(
                select(func.count(Job.id)).where(
                    Job.organization_id == org,
                    Job.status == JobStatus.RUNNING,
                    Job.locked_at < now - STALE_LOCK_AFTER,
                )
            )
            or 0
        ),
        "recent_failures": [
            {
                "id": j.id,
                "job_type": j.job_type,
                "attempts": j.attempts,
                "last_error_safe": j.last_error_safe,
                "updated_at": j.updated_at,
            }
            for j in failures
        ],
        "documents_failed": int(
            db.scalar(
                select(func.count(Document.id)).where(
                    Document.organization_id == org,
                    Document.processing_status == ProcessingStatus.FAILED,
                )
            )
            or 0
        ),
        "exports_unresolved": int(
            db.scalar(
                select(func.count(IntegrationSyncEvent.id)).where(
                    IntegrationSyncEvent.organization_id == org,
                    IntegrationSyncEvent.status.in_((*ACTIVE_SYNC_STATUSES, SyncStatus.FAILED)),
                )
            )
            or 0
        ),
        "approvals_overdue": int(
            db.scalar(
                select(func.count(ApprovalRequest.id)).where(
                    ApprovalRequest.organization_id == org,
                    ApprovalRequest.status == RequestStatus.PENDING,
                    ApprovalRequest.due_at < now,
                )
            )
            or 0
        ),
        "note": (
            "A queued job older than a few minutes means no worker is running (make worker). "
            "Failed documents and exports can be retried from their pages."
        ),
    }
