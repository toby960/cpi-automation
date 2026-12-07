"""Ask-your-data (plan §2.6).

The model only *chooses* one of five existing read-only report queries (and a project
code or vendor name to filter by). The report runs with the caller's own context, so
tenant scope and project restrictions are the report's own; numbers come from code,
never from the model, and the answer cites the report and records it used. No SQL is
ever produced by the model. The session is checked to be clean afterwards, so a tool
cannot mutate data.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.tasks import AskDataOut
from app.core.errors import AppError
from app.core.tenancy import OrgContext
from app.modules.ai_assist import features, service, validation
from app.modules.projects.models import Project
from app.modules.reporting import service as reports
from app.modules.vendors.models import Vendor

TOOLS: dict[str, str] = {
    "ap_aging": "Approved, unpaid supplier invoices by vendor and age bucket",
    "project_spend": "Budget, committed and invoiced amounts by project",
    "open_exceptions": "Open exceptions by severity",
    "vendor_spend": "Purchase orders, deliveries and invoice variances by vendor",
    "po_fulfillment": "Open purchase orders: received, invoiced and remaining",
}
REPORT_LINKS = {
    "ap_aging": "/reports?tab=aging",
    "project_spend": "/reports?tab=spend",
    "open_exceptions": "/exceptions",
    "vendor_spend": "/reports?tab=vendors",
    "po_fulfillment": "/reports?tab=fulfillment",
}
MAX_ROWS = 8


class ReadOnlyViolation(AppError):
    status_code = 500
    code = "internal_error"


@dataclass
class Answer:
    question: str
    tool: str | None
    answer: str
    rows: list[dict[str, Any]] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    note: str | None = None


def _money(v: Decimal) -> str:
    return f"{v:,.2f}"


Result = tuple[str, list[dict[str, Any]], list[dict[str, Any]]]


def _aging(db: Session, ctx: OrgContext, vendor_id: uuid.UUID | None) -> Result:
    aging = reports.ap_aging(db, ctx)
    rows = [
        r
        for r in aging.rows
        if (vendor_id is None or r.vendor_id == vendor_id) and r.approved_total > 0
    ]
    total = sum((r.approved_total for r in rows), Decimal("0"))
    top = sorted(rows, key=lambda r: -r.approved_total)[:MAX_ROWS]
    return (
        f"Approved, unpaid invoices total {_money(total)} across {len(rows)} vendor(s) "
        f"as of {aging.as_of}.",
        [
            {
                "vendor": r.vendor_name,
                "approved_total": str(r.approved_total),
                "invoices": r.invoice_count,
                "buckets": {k: str(v) for k, v in r.buckets.items()},
            }
            for r in top
        ],
        [{"type": "vendor", "id": r.vendor_id, "label": r.vendor_name} for r in top if r.vendor_id],
    )


def _spend(db: Session, ctx: OrgContext, project_id: uuid.UUID | None) -> Result:
    top = reports.project_totals(reports.project_spend(db, ctx, project_id))[:MAX_ROWS]
    return (
        "; ".join(
            f"{t.project_code}: budget {_money(t.budget)}, committed {_money(t.committed)}, "
            f"approved invoices {_money(t.invoiced_approved)}"
            for t in top
        )
        or "No project spend in your scope.",
        [
            {
                "project": t.project_code,
                "budget": str(t.budget),
                "committed": str(t.committed),
                "invoiced_approved": str(t.invoiced_approved),
                "percent_used": str(t.percent_used) if t.percent_used is not None else None,
            }
            for t in top
        ],
        [{"type": "project", "id": t.project_id, "label": t.project_code} for t in top],
    )


def _exceptions(db: Session, ctx: OrgContext) -> Result:
    counts = reports.exceptions_by_severity(db, ctx)
    total = sum(counts.values())
    parts = ", ".join(f"{n} {sev}" for sev, n in sorted(counts.items()))
    return (
        f"{total} open exception(s){': ' + parts if parts else ''}.",
        [{"severity": k, "open": v} for k, v in sorted(counts.items())],
        [],
    )


def _vendors(db: Session, ctx: OrgContext, vendor_id: uuid.UUID | None) -> Result:
    rows = [
        r
        for r in reports.vendor_performance(db, ctx)
        if vendor_id is None or r.vendor_id == vendor_id
    ]
    top = sorted(rows, key=lambda r: -r.purchase_orders)[:MAX_ROWS]
    return (
        "; ".join(
            f"{r.vendor_name}: {r.purchase_orders} PO(s), {r.deliveries} deliveries, "
            f"{r.invoices_with_variance} of {r.invoices} invoices with a variance"
            for r in top
        )
        or "No vendor activity yet.",
        [
            {
                "vendor": r.vendor_name,
                "purchase_orders": r.purchase_orders,
                "deliveries": r.deliveries,
                "invoices": r.invoices,
                "invoices_with_variance": r.invoices_with_variance,
            }
            for r in top
        ],
        [{"type": "vendor", "id": r.vendor_id, "label": r.vendor_name} for r in top],
    )


def _fulfillment(db: Session, ctx: OrgContext) -> Result:
    rows = reports.po_fulfillment(db, ctx)
    top = rows[:MAX_ROWS]
    overdue = sum(1 for r in rows if r.overdue)
    return (
        f"{len(rows)} open purchase order(s), {overdue} overdue for delivery.",
        [
            {
                "po_number": r.po_number,
                "vendor": r.vendor_name,
                "status": r.status,
                "percent_received": str(r.percent_received)
                if r.percent_received is not None
                else None,
                "overdue": r.overdue,
            }
            for r in top
        ],
        [{"type": "purchase_order", "id": r.purchase_order_id, "label": r.po_number} for r in top],
    )


def _run(
    db: Session,
    ctx: OrgContext,
    tool: str,
    project_id: uuid.UUID | None,
    vendor_id: uuid.UUID | None,
) -> Result:
    if tool == "ap_aging":
        return _aging(db, ctx, vendor_id)
    if tool == "project_spend":
        return _spend(db, ctx, project_id)
    if tool == "open_exceptions":
        return _exceptions(db, ctx)
    if tool == "vendor_spend":
        return _vendors(db, ctx, vendor_id)
    return _fulfillment(db, ctx)


def ask(db: Session, ctx: OrgContext, question: str) -> Answer:
    features.require_enabled(db, ctx.organization_id, "ask_data")
    question = validation.clean_text(question, 300, single_line=True)
    project_codes = {
        p.project_code: p.id
        for p in db.scalars(select(Project).where(Project.organization_id == ctx.organization_id))
        if not ctx.is_project_scoped or p.id in ctx.project_ids
    }
    vendors = {
        v.display_name: v.id
        for v in db.scalars(select(Vendor).where(Vendor.organization_id == ctx.organization_id))
    }
    answer = service.call_model(
        db,
        service.CallSite(ctx, "ask_data", "organization", ctx.organization_id),
        "ask_data",
        {
            "question": question,
            "tools": TOOLS,
            "project_codes": sorted(project_codes),
            "vendor_names": sorted(vendors),
        },
    )
    if not isinstance(answer.output, AskDataOut):
        return Answer(question, None, "I could not answer that.", note=answer.note)
    tool = validation.choice_in(answer.output.tool, TOOLS)
    project_code = validation.choice_in(answer.output.project_code, project_codes)
    vendor_name = validation.choice_in(answer.output.vendor_name, vendors)
    if tool is None:
        result = Answer(
            question,
            None,
            "I can answer questions about AP aging, project spend, open exceptions, vendor "
            "activity and open purchase orders.",
        )
    else:
        text, rows, cites = _run(
            db, ctx, tool, project_codes.get(project_code or ""), vendors.get(vendor_name or "")
        )
        if db.new or db.dirty or db.deleted:  # a report must never write
            db.rollback()
            raise ReadOnlyViolation("Report tools must be read-only")
        filters = [f for f in (project_code, vendor_name) if f]
        result = Answer(
            question,
            tool,
            text,
            rows,
            [
                {
                    "type": "report",
                    "id": tool,
                    "label": TOOLS[tool],
                    "link": REPORT_LINKS[tool],
                    "filters": filters,
                },
                *cites,
            ],
        )
    service.record_call(
        db,
        ctx,
        feature="ask_data",
        entity_type="organization",
        entity_id=ctx.organization_id,
        answer=answer,
        output={"question": question, "tool": tool},
    )
    return result
