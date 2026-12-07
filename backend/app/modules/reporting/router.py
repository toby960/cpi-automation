"""Dashboard and reports (Phase 9). Every number is a live, tenant-scoped database query.
Metrics the caller may not see are returned as null rather than zero."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.csvutil import to_csv
from app.core.database import get_db
from app.core.money import AmountField
from app.core.permissions import Permission
from app.core.schemas import ResponseModel
from app.core.tenancy import OrgContext
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import require
from app.modules.cost_codes.models import CostCode
from app.modules.materials.models import Material
from app.modules.organizations.models import Organization
from app.modules.projects.models import Project, ProjectStatus
from app.modules.reporting import calc, service
from app.modules.vendors.models import Vendor, VendorStatus

router = APIRouter(prefix="/reports", tags=["reports"])
DbSession = Annotated[Session, Depends(get_db)]
CanReport = Annotated[OrgContext, Depends(require(Permission.REPORTS_READ))]


# --- Shared schemas -----------------------------------------------------------------------------


class RateOut(ResponseModel):
    numerator: int
    denominator: int
    percent: Decimal | None
    sufficient_data: bool


def rate_out(r: calc.Rate) -> RateOut:
    return RateOut(
        numerator=r.numerator,
        denominator=r.denominator,
        percent=r.percent,
        sufficient_data=r.sufficient,
    )


class DurationOut(ResponseModel):
    count: int
    median_hours: Decimal | None
    average_hours: Decimal | None
    sufficient_data: bool


def duration_out(d: calc.Durations) -> DurationOut:
    return DurationOut(
        count=d.count,
        median_hours=d.median_hours,
        average_hours=d.average_hours,
        sufficient_data=d.sufficient,
    )


def csv_response(db: Session, ctx: OrgContext, name: str, text: str, rows: int) -> Response:
    record_audit(
        db,
        ctx=ctx,
        action="report.exported",
        entity_type="report",
        entity_id=None,
        after={"report": name, "rows": rows},
    )
    db.commit()
    stamp = datetime.now(UTC).date().isoformat()
    return Response(
        content=text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{name}-{stamp}.csv"',
            "Cache-Control": "no-store",
        },
    )


CSV_RESPONSES: dict[int | str, dict[str, Any]] = {200: {"content": {"text/csv": {}}}}


# --- AP aging -----------------------------------------------------------------------------------


class AgingBuckets(ResponseModel):
    current: AmountField
    days_1_30: AmountField
    days_31_60: AmountField
    days_61_90: AmountField
    days_over_90: AmountField
    no_due_date: AmountField


class AgingRowOut(ResponseModel):
    vendor_id: uuid.UUID | None
    vendor_name: str
    buckets: AgingBuckets
    approved_total: AmountField
    in_process_total: AmountField
    invoice_count: int


class AgingOut(ResponseModel):
    as_of: date
    include_exported: bool
    rows: list[AgingRowOut]
    totals: AgingRowOut
    note: str


def _aging_row(r: service.AgingRow) -> AgingRowOut:
    return AgingRowOut(
        vendor_id=r.vendor_id,
        vendor_name=r.vendor_name,
        buckets=AgingBuckets(**r.buckets),
        approved_total=r.approved_total,
        in_process_total=r.in_process_total,
        invoice_count=r.invoice_count,
    )


AGING_NOTE = (
    "Approved bills by days past due. Payments are not tracked in this system, so exported bills "
    "stay listed until payment tracking exists; untick 'include exported' to see only bills not "
    "yet in accounting. 'In process' is invoices received but not yet approved."
)


def _aging(db: Session, ctx: OrgContext, as_of: date | None, include_exported: bool) -> AgingOut:
    rep = service.ap_aging(db, ctx, as_of, include_exported)
    return AgingOut(
        as_of=rep.as_of,
        include_exported=rep.include_exported,
        rows=[_aging_row(r) for r in rep.rows],
        totals=_aging_row(rep.totals),
        note=AGING_NOTE,
    )


@router.get("/ap-aging", response_model=AgingOut)
def ap_aging(
    ctx: CanReport,
    db: DbSession,
    as_of: Annotated[date | None, Query()] = None,
    include_exported: Annotated[bool, Query()] = True,
) -> AgingOut:
    return _aging(db, ctx, as_of, include_exported)


@router.get("/ap-aging.csv", response_class=Response, responses=CSV_RESPONSES)
def ap_aging_csv(
    ctx: CanReport,
    db: DbSession,
    as_of: Annotated[date | None, Query()] = None,
    include_exported: Annotated[bool, Query()] = True,
) -> Response:
    rep = _aging(db, ctx, as_of, include_exported)
    rows = [
        [
            r.vendor_name,
            *r.buckets.model_dump().values(),
            r.approved_total,
            r.in_process_total,
            r.invoice_count,
        ]
        for r in [*rep.rows, rep.totals]
    ]
    header = ["vendor", *calc.AGING_BUCKETS, "approved_total", "in_process_total", "invoices"]
    return csv_response(db, ctx, "ap-aging", to_csv(header, rows), len(rows))


# --- Project spend ------------------------------------------------------------------------------


class SpendRowOut(ResponseModel):
    project_id: uuid.UUID
    project_code: str
    project_name: str
    cost_code_id: uuid.UUID | None
    cost_code: str
    cost_code_name: str
    budget: AmountField
    committed: AmountField
    invoiced_approved: AmountField
    invoiced_pending: AmountField
    exposure: AmountField
    remaining: AmountField
    percent_used: Decimal | None
    over_budget: bool


class ProjectTotalOut(ResponseModel):
    project_id: uuid.UUID
    project_code: str
    project_name: str
    budget: AmountField
    committed: AmountField
    invoiced_approved: AmountField
    invoiced_pending: AmountField
    exposure: AmountField
    percent_used: Decimal | None
    over_budget_lines: int


class SpendOut(ResponseModel):
    projects: list[ProjectTotalOut]
    lines: list[SpendRowOut]
    definitions: dict[str, str]


SPEND_DEFINITIONS = {
    "budget": "Latest budget version effective today.",
    "committed": "Approved-or-later purchase order lines (ordered minus cancelled) at PO price.",
    "invoiced_approved": "Invoice lines on approved, ready-for-export or exported invoices.",
    "invoiced_pending": "Invoice lines still matching, in exception or awaiting approval.",
    "exposure": "The greater of committed and approved invoiced, per cost code.",
}


def _spend_row(r: service.SpendRow) -> SpendRowOut:
    return SpendRowOut(
        project_id=r.project_id,
        project_code=r.project_code,
        project_name=r.project_name,
        cost_code_id=r.cost_code_id,
        cost_code=r.cost_code,
        cost_code_name=r.cost_code_name,
        budget=r.budget,
        committed=r.committed,
        invoiced_approved=r.invoiced_approved,
        invoiced_pending=r.invoiced_pending,
        exposure=r.exposure,
        remaining=r.remaining,
        percent_used=r.percent_used,
        over_budget=r.over_budget and r.budget > 0,
    )


def _spend(db: Session, ctx: OrgContext, project_id: uuid.UUID | None) -> SpendOut:
    rows = service.project_spend(db, ctx, project_id)
    return SpendOut(
        projects=[ProjectTotalOut(**vars(t)) for t in service.project_totals(rows)],
        lines=[_spend_row(r) for r in rows],
        definitions=SPEND_DEFINITIONS,
    )


@router.get("/project-spend", response_model=SpendOut)
def project_spend(
    ctx: CanReport, db: DbSession, project_id: Annotated[uuid.UUID | None, Query()] = None
) -> SpendOut:
    return _spend(db, ctx, project_id)


@router.get("/project-spend.csv", response_class=Response, responses=CSV_RESPONSES)
def project_spend_csv(
    ctx: CanReport, db: DbSession, project_id: Annotated[uuid.UUID | None, Query()] = None
) -> Response:
    out = _spend(db, ctx, project_id)
    fields = [
        "project_code",
        "project_name",
        "cost_code",
        "cost_code_name",
        "budget",
        "committed",
        "invoiced_approved",
        "invoiced_pending",
        "exposure",
        "remaining",
        "percent_used",
        "over_budget",
    ]
    rows = [[getattr(r, f) for f in fields] for r in out.lines]
    return csv_response(db, ctx, "project-spend", to_csv(fields, rows), len(rows))


# --- PO fulfillment -----------------------------------------------------------------------------


class FulfillmentOut(ResponseModel):
    purchase_order_id: uuid.UUID
    po_number: str
    status: str
    vendor_name: str
    project_code: str
    expected_delivery_date: date | None
    ordered_amount: AmountField
    received_value: AmountField
    invoiced_amount: AmountField
    invoiced_pending_amount: AmountField
    unit_of_measure: str | None
    mixed_units: bool
    quantity_open: Decimal | None
    quantity_accepted: Decimal | None
    quantity_remaining: Decimal | None
    percent_received: Decimal | None
    overdue: bool
    deliveries: int


@router.get("/po-fulfillment", response_model=list[FulfillmentOut])
def po_fulfillment(
    ctx: CanReport, db: DbSession, open_only: Annotated[bool, Query()] = True
) -> list[FulfillmentOut]:
    return [FulfillmentOut(**vars(r)) for r in service.po_fulfillment(db, ctx, open_only)]


@router.get("/po-fulfillment.csv", response_class=Response, responses=CSV_RESPONSES)
def po_fulfillment_csv(
    ctx: CanReport, db: DbSession, open_only: Annotated[bool, Query()] = True
) -> Response:
    rows = service.po_fulfillment(db, ctx, open_only)
    fields = [
        "po_number",
        "status",
        "vendor_name",
        "project_code",
        "expected_delivery_date",
        "ordered_amount",
        "received_value",
        "invoiced_amount",
        "invoiced_pending_amount",
        "unit_of_measure",
        "quantity_open",
        "quantity_accepted",
        "quantity_remaining",
        "percent_received",
        "overdue",
        "deliveries",
    ]
    data = [[getattr(r, f) for f in fields] for r in rows]
    return csv_response(db, ctx, "po-fulfillment", to_csv(fields, data), len(data))


# --- Vendor performance -------------------------------------------------------------------------


class VendorOut(ResponseModel):
    vendor_id: uuid.UUID
    vendor_code: str
    vendor_name: str
    purchase_orders: int
    deliveries: int
    on_time: RateOut
    damage_reject_percent: Decimal | None
    invoices: int
    invoice_variance: RateOut
    sufficient_data: bool


def _vendor(v: service.VendorRow) -> VendorOut:
    return VendorOut(
        vendor_id=v.vendor_id,
        vendor_code=v.vendor_code,
        vendor_name=v.vendor_name,
        purchase_orders=v.purchase_orders,
        deliveries=v.deliveries,
        on_time=rate_out(v.on_time),
        damage_reject_percent=v.damage_reject_percent,
        invoices=v.invoices,
        invoice_variance=rate_out(v.variance_rate),
        sufficient_data=v.sufficient_data,
    )


@router.get("/vendor-performance", response_model=list[VendorOut])
def vendor_performance(ctx: CanReport, db: DbSession) -> list[VendorOut]:
    return [_vendor(v) for v in service.vendor_performance(db, ctx)]


@router.get("/vendor-performance.csv", response_class=Response, responses=CSV_RESPONSES)
def vendor_performance_csv(ctx: CanReport, db: DbSession) -> Response:
    rows = [_vendor(v) for v in service.vendor_performance(db, ctx)]
    header = [
        "vendor_code",
        "vendor_name",
        "purchase_orders",
        "deliveries",
        "on_time_percent",
        "damage_reject_percent",
        "invoices",
        "invoice_variance_percent",
        "sufficient_data",
    ]
    data = [
        [
            v.vendor_code,
            v.vendor_name,
            v.purchase_orders,
            v.deliveries,
            v.on_time.percent,
            v.damage_reject_percent,
            v.invoices,
            v.invoice_variance.percent,
            v.sufficient_data,
        ]
        for v in rows
    ]
    return csv_response(db, ctx, "vendor-performance", to_csv(header, data), len(data))


# --- Processing performance ---------------------------------------------------------------------


class PerformanceOut(ResponseModel):
    window_days: int
    since: datetime
    invoices_received: int
    exception_rate: RateOut
    touchless_rate: RateOut
    receipt_to_approval: DurationOut
    approval_to_export: DurationOut
    approval_decision_time: DurationOut
    requisition_to_po: DurationOut
    approvals_pending_by_age: dict[str, int]
    approvals_overdue: int
    exceptions_by_type: list[dict[str, Any]]
    throughput: list[dict[str, Any]]
    documents_by_status: dict[str, int]
    extractions_by_provider: dict[str, int]
    ai_calls: int
    ai_prompt_tokens: int
    ai_completion_tokens: int
    extraction_review_rate: RateOut
    ai_by_feature: list[dict[str, Any]]
    note: str


PERF_NOTE = (
    f"Rates and times need at least {calc.MIN_SAMPLE} records in the window; otherwise they show "
    "as insufficient data. AI cost is reported as tokens only: prices change, so no currency "
    "estimate is made."
)


def _perf(db: Session, ctx: OrgContext, days: int) -> PerformanceOut:
    p = service.processing_performance(db, ctx, days)
    return PerformanceOut(
        window_days=p.window_days,
        since=p.since,
        invoices_received=p.invoices_received,
        exception_rate=rate_out(p.exception_rate),
        touchless_rate=rate_out(p.touchless_rate),
        receipt_to_approval=duration_out(p.receipt_to_approval),
        approval_to_export=duration_out(p.approval_to_export),
        approval_decision_time=duration_out(p.approval_decision_time),
        requisition_to_po=duration_out(p.requisition_to_po),
        approvals_pending_by_age=p.approvals_pending_by_age,
        approvals_overdue=p.approvals_overdue,
        exceptions_by_type=p.exceptions_by_type,
        throughput=p.throughput,
        documents_by_status=p.documents_by_status,
        extractions_by_provider=p.extractions_by_provider,
        ai_calls=p.ai_calls,
        ai_prompt_tokens=p.ai_prompt_tokens,
        ai_completion_tokens=p.ai_completion_tokens,
        extraction_review_rate=rate_out(p.extraction_review_rate),
        ai_by_feature=p.ai_by_feature,
        note=PERF_NOTE,
    )


Days = Annotated[int, Query(ge=7, le=366)]


@router.get("/processing-performance", response_model=PerformanceOut)
def processing_performance(ctx: CanReport, db: DbSession, days: Days = 90) -> PerformanceOut:
    return _perf(db, ctx, days)


@router.get("/processing-performance.csv", response_class=Response, responses=CSV_RESPONSES)
def processing_performance_csv(ctx: CanReport, db: DbSession, days: Days = 90) -> Response:
    p = _perf(db, ctx, days)
    header = [
        "week",
        "invoices_received",
        "invoices_approved",
        "invoices_exported",
        "documents_uploaded",
    ]
    data = [[w[h] for h in header] for w in p.throughput]
    return csv_response(db, ctx, "processing-throughput", to_csv(header, data), len(data))


# --- Dashboard ----------------------------------------------------------------------------------


class SpendSummaryOut(ResponseModel):
    project_id: uuid.UUID
    project_code: str
    project_name: str
    budget: AmountField
    exposure: AmountField
    percent_used: Decimal | None
    over_budget_lines: int


class ActivityOut(ResponseModel):
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    actor_type: str
    actor_name: str | None
    created_at: datetime


class AutomationOut(ResponseModel):
    window_days: int
    invoices_received: int
    exception_rate: RateOut
    touchless_rate: RateOut
    extractions_by_provider: dict[str, int]
    ai_calls: int


class DashboardOut(ResponseModel):
    is_demo: bool
    active_projects: int | None
    total_projects: int | None
    active_vendors: int | None
    approved_vendors: int | None
    active_materials: int | None
    active_cost_codes: int | None
    invoices: dict[str, int] | None = None
    exceptions_by_severity: dict[str, int] | None = None
    purchasing: dict[str, int] | None = None
    ap_aging: AgingBuckets | None = None
    ap_in_process: AmountField | None = None
    project_spend: list[SpendSummaryOut] | None = None
    recent_activity: list[ActivityOut] | None = None
    automation: AutomationOut | None = None


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_READ))], db: DbSession
) -> DashboardOut:
    org = ctx.organization_id

    def count(stmt: Select[Any]) -> int:
        return int(db.scalar(stmt) or 0)

    out = DashboardOut(
        is_demo=db.get_one(Organization, org).is_demo,
        active_projects=None,
        total_projects=None,
        active_vendors=None,
        approved_vendors=None,
        active_materials=None,
        active_cost_codes=None,
    )
    if ctx.can(Permission.PROJECTS_READ):
        base = select(func.count()).select_from(Project).where(Project.organization_id == org)
        if ctx.is_project_scoped:
            base = base.where(Project.id.in_(ctx.project_ids))
        out.total_projects = count(base)
        out.active_projects = count(base.where(Project.status == ProjectStatus.ACTIVE))
    if ctx.can(Permission.VENDORS_READ):
        vendors = (
            select(func.count())
            .select_from(Vendor)
            .where(Vendor.organization_id == org, Vendor.status == VendorStatus.ACTIVE)
        )
        out.active_vendors = count(vendors)
        out.approved_vendors = count(vendors.where(Vendor.approved_vendor.is_(True)))
    if ctx.can(Permission.MATERIALS_READ):
        out.active_materials = count(
            select(func.count())
            .select_from(Material)
            .where(Material.organization_id == org, Material.active.is_(True))
        )
    if ctx.can(Permission.COST_CODES_READ):
        out.active_cost_codes = count(
            select(func.count())
            .select_from(CostCode)
            .where(CostCode.organization_id == org, CostCode.active.is_(True))
        )
    if ctx.can(Permission.INVOICES_READ):
        out.invoices = service.invoice_counts(db, ctx)
    if ctx.can(Permission.EXCEPTIONS_READ):
        out.exceptions_by_severity = service.exceptions_by_severity(db, ctx)
    if ctx.can(Permission.PURCHASE_ORDERS_READ):
        out.purchasing = service.purchasing_counts(db, ctx)
    if ctx.can(Permission.REPORTS_READ):
        aging = service.ap_aging(db, ctx)
        out.ap_aging = AgingBuckets(**aging.totals.buckets)
        out.ap_in_process = aging.totals.in_process_total
        totals = service.project_totals(service.project_spend(db, ctx))
        out.project_spend = [
            SpendSummaryOut(
                project_id=t.project_id,
                project_code=t.project_code,
                project_name=t.project_name,
                budget=t.budget,
                exposure=t.exposure,
                percent_used=t.percent_used,
                over_budget_lines=t.over_budget_lines,
            )
            for t in sorted(totals, key=lambda t: -(t.percent_used or Decimal("-1")))[:6]
        ]
        if not ctx.is_project_scoped:
            p = service.processing_performance(db, ctx, 30)
            out.automation = AutomationOut(
                window_days=30,
                invoices_received=p.invoices_received,
                exception_rate=rate_out(p.exception_rate),
                touchless_rate=rate_out(p.touchless_rate),
                extractions_by_provider=p.extractions_by_provider,
                ai_calls=p.ai_calls,
            )
    if ctx.can(Permission.AUDIT_READ):
        out.recent_activity = [ActivityOut(**a) for a in service.recent_activity(db, ctx)]
    return out


# --- Operations ---------------------------------------------------------------------------------


class FailedJobOut(ResponseModel):
    id: uuid.UUID
    job_type: str
    attempts: int
    last_error_safe: str | None
    updated_at: datetime


class OperationsOut(ResponseModel):
    jobs_by_status: dict[str, dict[str, int]]
    oldest_queued_minutes: Decimal | None
    stuck_running: int
    recent_failures: list[FailedJobOut]
    documents_failed: int
    exports_unresolved: int
    approvals_overdue: int
    note: str


@router.get("/operations", response_model=OperationsOut)
def operations(ctx: CanReport, db: DbSession) -> OperationsOut:
    """Background-work health for this organization (§10.2). Safe error text only."""
    service.require_org_wide(ctx)
    return OperationsOut(**service.operations(db, ctx))
