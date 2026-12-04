# Reporting (Phase 9)

Every figure is a live, tenant-scoped database query. Nothing is estimated, extrapolated or
produced by AI. Demo organizations are labelled on the overview. Metric definitions are below, and
the same definitions are returned by the API where they apply.

## Who sees what

| Role | Overview | Reports |
|------|----------|---------|
| Owner, admin, finance controller, AP specialist, procurement manager, auditor | Every section they have the underlying permission for | All five reports |
| Project manager | AP, exceptions, purchasing and spend for **their projects** | AP aging, project spend, PO fulfillment (their projects). Processing and vendor reports are organization-wide, so they are refused (403). |
| Site supervisor | Master-data counts only | None (`reports:read` not granted) |

A section the caller may not see is returned as `null`, never as zero.

## Definitions

| Metric | Definition |
|--------|------------|
| Budget | Latest budget version effective today, per project and cost code. History is never overwritten. |
| Committed | Lines of POs that are approved or later (approved, sent, acknowledged, partially or fully received, closed): (ordered − cancelled) × PO unit price. |
| Approved invoiced | Invoice line totals on approved, ready-for-export or exported invoices. A line's cost code is its own, else its PO line's. |
| Pending invoiced | Invoice line totals still matching, in exception or awaiting approval. This can include a suspected duplicate under review. |
| Header charges | Tax + shipping − discount, shown as a separate "(tax, shipping, discounts)" row so project totals reconcile with invoice totals. |
| Exposure | The greater of committed and approved invoiced, per cost code. Budget used % = exposure ÷ budget. |
| AP aging | Approved bills (approved, ready for export, exported) by days past due on the as-of date: not yet due (incl. due today), 1–30, 31–60, 61–90, over 90, no due date. **Payments are not tracked**, so exported bills stay in aging; "include exported" can be switched off. "In process" is invoices received but not yet approved. |
| Overdue delivery | Open PO with an expected delivery date before today (organization timezone) and quantity still to receive. |
| Received value | Accepted quantity (capped at the open quantity) × PO unit price, from confirmed or disputed deliveries (reversed deliveries excluded). |
| PO % received | **By value**: received value ÷ ordered line value ((ordered − cancelled) × unit price, before tax/shipping). Quantities in different units are never added (QA REP-02): `quantity_open/accepted/remaining` are only filled when every line uses the same unit (`unit_of_measure`), otherwise null with `mixed_units: true`. Quantities have 4 decimals, money 2. |
| PO invoiced | `invoiced_amount`: totals of approved, ready-for-export or exported invoices on the PO. `invoiced_pending_amount`: invoices still matching, in exception or awaiting approval (QA REP-04). All matching POs are listed (no row cap). |
| Had an exception | Invoices received in the period that had at least one exception, open or resolved. |
| Approved with no exception | Of invoices received in the period that are now approved or later, those that never had an exception. |
| Receipt → approval | Invoice `received_at` to the completion of its approval request. |
| Approval → export | Approval completion to the accounting system's confirmation. |
| Requisition → draft PO | Requisition creation to its conversion (`requisition.converted` audit event). |
| Machine extractions sent to review | Extractions by the rules, mock or OpenAI tiers that produced review reasons. |
| AI use | Count of paid (OpenAI) extraction calls and the prompt/completion tokens they reported. **No currency estimate**: prices change and are not configured. |
| Vendor on time | Counted deliveries received on or before the PO's expected date, comparing the receipt's **organization-timezone** calendar date (QA REP-01). Deliveries on POs without an expected date are not evaluable. |
| Weekly throughput | ISO weeks of the organization's timezone (QA REP-05). |

## Minimum samples

Rates and durations need at least **5** records in the window (vendor rates: **3** deliveries or
invoices). Below that, the API returns `percent: null` / `sufficient_data: false` and the UI shows
"Not enough data (n)". The raw counts are always returned.

## CSV

`/reports/{ap-aging|project-spend|po-fulfillment|vendor-performance|processing-performance}.csv`.
Cells are formula-safe (`app/core/csvutil.py`: text starting with `= + - @`, tab or CR is prefixed
with `'`; plain signed numbers such as `-550.00` stay numeric, QA REP-03), the response is
`no-store`, and each download is audited as `report.exported`. The processing CSV contains the
weekly throughput table only; rates and durations are in the API/UI (QA REP-07).

Record timelines (`/invoices/{id}/timeline`, `/purchase-orders/{id}/timeline`) return the newest 500
events in chronological order; the complete history is in the audit log (QA REP-08).

## Not implemented

- **Natural-language questions** (§13 Phase 9 "if safe") are deferred (D-60). They would need an LLM
  call per question, against the request to keep AI use minimal. The structured reports cover the
  §8.2 and §14 metrics.
- Payment tracking, cash requirements forecast and budget forecasting.
