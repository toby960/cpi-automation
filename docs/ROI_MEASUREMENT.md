# ROI and Pilot Measurement Plan

How a pilot measures the effect of the platform, following `CLAUDE.md` §14. The rules:

1. **No savings are claimed before a baseline exists.** Every figure below is a placeholder until
   it is measured. Nothing in this repository is a measured customer result; the demo organization
   (ABC Construction Group) is fictional and its data must never be used as evidence.
2. Report **observed** metrics only. Do not present estimates as achieved savings.
3. Recovered staff capacity is not eliminated headcount and not cash. Each result states which
   kind it is (section 6).
4. Keep three kinds of figure apart: measured by the product, verified by the customer, and
   projected.

Placeholder convention: `[to be measured]` for a value to be collected, `[to be agreed]` for a
decision to be made with the customer, `[customer to verify]` for a figure only the customer's
records can confirm.

## 1. What the product measures, and what it does not

Source: `docs/REPORTING.md` and `backend/app/modules/reporting/`. Every figure is a live,
tenant-scoped database query. Rates and durations need at least **5** records in the window (vendor
rates need 3); below that the API returns `null` and the UI shows "Not enough data (n)". Raw
counts are always returned.

### 1.1 Product-reported metrics

| Product metric (API field) | Definition | Where |
|----------------------------|------------|-------|
| Invoices received (`invoices_received`) | Invoices with `received_at` in the window | `GET /reports/processing-performance?days=N` (N from 7 to 366, default 90) |
| Exception rate (`exception_rate`) | Of invoices received in the window, the share that had at least one exception, open or resolved | same |
| Approved with no exception (`touchless_rate`) | Of invoices received in the window that are now approved or later, the share that never had an exception | same; also on the Overview (last 30 days) |
| Receipt to approval (`receipt_to_approval`) | Invoice `received_at` to completion of its approval request; median and average hours | same |
| Approval to export (`approval_to_export`) | Approval completion to the accounting system's confirmation; median and average hours | same |
| Approval decision time (`approval_decision_time`) | Approval request creation to approval or rejection, all document types; median and average hours | same |
| Approvals pending by age, overdue (`approvals_pending_by_age`, `approvals_overdue`) | Open requests by age bucket (under 1 day, 1 to 2, 2 to 5, over 5 days); count past `due_at` | same |
| Requisition to draft PO (`requisition_to_po`) | Requisition creation to its conversion (`requisition.converted`); median and average hours. Ends at the **draft** PO, not at PO approval or sending | same |
| Exceptions by type (`exceptions_by_type`) | Raised, still open, and median hours to resolve, per type, for exceptions created in the window. Includes `approval_overdue` exceptions, which belong to approvals, not invoices | same |
| Weekly throughput (`throughput`) | ISO-week counts of invoices received, approved, exported and documents uploaded | same |
| Documents by status (`documents_by_status`) | Counts of documents in the window by processing status (for example `failed`) | same |
| Extraction tiers and AI use (`extractions_by_provider`, `ai_calls`, `ai_prompt_tokens`, `ai_completion_tokens`) | Extractions by provider (rules, mock, openai, human_review); paid OpenAI calls and the tokens reported. **Tokens only; no currency estimate** | same |
| Extraction sent to review (`extraction_review_rate`) | Share of machine extractions (not human revisions) that produced review reasons | same |
| AP aging | Approved bills by days past due, plus "in process". Payments are not tracked | `GET /reports/ap-aging` |
| Project spend vs budget | Budget, committed, approved invoiced, pending invoiced, exposure, budget used % | `GET /reports/project-spend` |
| PO fulfillment | Ordered, accepted and remaining quantity; overdue deliveries | `GET /reports/po-fulfillment` |
| Vendor performance | On-time deliveries, damaged or rejected quantity, invoices with variance (minimum 3 records) | `GET /reports/vendor-performance` |
| Operations health | Jobs by type and status, oldest queued job, stuck running jobs, recent failures, failed documents, unresolved exports, overdue approvals. For pilot monitoring, not an ROI metric | `GET /reports/operations` |

CSV downloads exist for all five reports (`.csv` suffix); each download is audited as
`report.exported`. Organization-wide reports (processing performance, vendor performance) need
`reports:read` and refuse project-scoped roles; use an owner, finance controller, AP specialist,
procurement manager, admin or auditor.

Naming caution: "Approved with no exception" is an **exception-free** rate. It does not mean
"touchless": a person still reviews extractions that need review and a person always approves.
Do not call it automation or straight-through processing in customer material.

### 1.2 What must be collected manually

| Needed for | Why the product cannot supply it |
|------------|----------------------------------|
| Staff time (handling, review, matching, follow-ups) | The product records elapsed time between events, not hands-on effort. |
| Baseline of the current process | The product has no data from before go-live. |
| Manual supplier follow-ups | Calls and emails outside the platform are not recorded. Exceptions in `waiting_external` are only a partial signal. |
| Delivery-to-invoice matching time (current process) | Only the platform's receipt-to-approval span is measured, and only after go-live. |
| Share of invoices needing human correction | Not a reported figure. Correction events exist in the audit log (`invoice.corrected`, and `document.extraction_reviewed` with `corrected_fields`) and can be listed through `GET /audit-logs` (filter `action=invoice.corrected`, `audit:read`) or counted by a query, but no report does it. |
| Days to pay, late-payment fees, early-payment discounts, duplicate payments | Payments are not tracked and no payment is initiated. These come from the customer's accounting and bank records. |
| Labor cost, software and hosting cost, implementation cost | Customer and vendor finance data. AI cost is tokens only; convert with the provider's current price list at the time of reporting, and state the price used. |
| Headcount, AP employee count | Customer HR data. |

## 2. Baseline collection

The baseline is taken **before** go-live on the same invoices, people and time of month that will
be compared afterward. The platform cannot produce it.

| Metric | What to collect | How | Who | Duration |
|--------|-----------------|-----|-----|----------|
| Invoices received per month | Count of supplier invoices received | Customer's accounting system or AP inbox and spreadsheet export | Customer AP lead | [baseline window to be agreed; recommend at least one full month-end close] |
| Invoice handling effort | Minutes of hands-on work per invoice, split by task: data entry or review, PO and delivery lookup, exception chasing, approval chasing, export or keying into accounting | Time log by AP staff on a random sample of invoices, or structured observation. Record sample size and how invoices were chosen | AP staff; observer | [to be agreed] |
| Invoice cycle time | Received date, approval date, entry or export date per invoice | Customer's accounting system or email timestamps | Customer AP lead | same window |
| Approval cycle time | Date sent for approval, date decided | Email or accounting system | Customer AP lead | same window |
| Requisition to PO time | Request date, PO issue date | Email, spreadsheet or accounting history, on a sample | Procurement | same window |
| Delivery to invoice match effort | Minutes to compare invoice, PO and delivery ticket | Time log on a sample | AP staff | same window |
| Exceptions per 100 invoices | Count of invoices with a discrepancy (price, quantity, missing PO, duplicate, other), counted by the same categories used in the platform | AP log, or review of the sample | AP staff | same window |
| Share needing human correction | Invoices where a person had to fix the captured data | Sample review | AP staff | same window |
| Manual supplier follow-ups | Number of calls and emails to suppliers about invoices or deliveries | Tally sheet kept by AP and procurement | AP, procurement | same window |
| Duplicate payment incidents, late fees, early-payment discounts | Verified incidents and amounts | Customer finance records and bank or accounting reports | Customer controller `[customer to verify]` | [to be agreed; these events are rare, so a longer look-back may be needed] |
| Labor cost | Loaded hourly rate per AP and procurement role (salary, taxes, benefits, overhead as the customer defines it) | Customer finance or HR | Customer controller `[customer to verify]` | one-off |
| Current tool cost | Subscriptions and any outsourced AP cost | Customer finance | Customer controller | one-off |

Baseline rules:

- Record the **method and sample size** next to each number. A figure from a handful of invoices is
  labelled as such.
- Record what is excluded (for example, credit notes, which the platform does not export).
- Have the customer sign off the baseline worksheet before go-live. Keep the raw logs.
- Do not collect personal data beyond what is needed (staff names are not required; use role).
- Keep baseline records out of the repository and out of the platform's demo data.

### Baseline worksheet (one row per metric)

| Metric | Unit | Baseline value | n | Period | Method | Collected by | Customer sign-off |
|--------|------|----------------|---|--------|--------|--------------|-------------------|
| [metric] | [unit] | [to be measured] | [to be measured] | [to be agreed] | [method] | [role] | [date] |

## 3. Post-implementation measurement

Measure with the same definitions and over comparable periods (same length, comparable month-end
position). For each period:

1. Pull the processing-performance report for the window (`days` chosen to match the baseline
   window) and download the CSV. Record the window, the number of records, and the report
   timestamp.
2. Pull AP aging, project spend, PO fulfillment and vendor performance as needed.
3. Repeat the manual measurements (time log, follow-up tally) with the same method and sampling.
4. Record adoption: share of invoices actually processed in the platform versus outside it. A
   result computed on part of the volume says so.
5. Record anything else that changed in the period (staffing, volume, new suppliers, month-end).

Exclude the platform's seeded demo records from any customer calculation. Check that the Overview
does not show the demo label for the pilot organization.

## 4. Metric definitions and formulas

Operational metrics (§14), with the source of each.

| Metric | Formula or definition | Source |
|--------|-----------------------|--------|
| Average invoice handling time (effort) | Sum of logged minutes / invoices sampled | Manual time log, baseline and after |
| Average extraction and review time | Sum of review minutes / documents reviewed | Manual time log. Product proxy: `extraction_review_rate` |
| Average invoice approval cycle time | Median and mean hours from approval request creation to decision | Product: `approval_decision_time`; baseline: manual |
| Invoice receipt-to-approval time | Median and mean hours | Product: `receipt_to_approval`; baseline: manual dates |
| Average requisition-to-PO time | Median and mean hours | Product: `requisition_to_po` (to draft PO); baseline: manual |
| Delivery-to-invoice matching time | Sum of matching minutes / invoices matched | Manual time log, baseline and after |
| Manual supplier follow-ups | Count in the period | Manual tally |
| Invoices processed per AP employee | Invoices received in the period / AP full-time equivalents | Product: `invoices_received`; FTE from customer |
| Exceptions per 100 invoices | (Invoice exceptions raised / invoices received) x 100, from `exceptions_by_type` excluding `approval_overdue`; the product's `exception_rate` is the share of invoices with at least one exception, which is a different number | Product; baseline: manual |
| Share of invoices requiring human correction | Invoices with at least one `invoice.corrected` event / invoices created | Audit log API or query (not a standard report); baseline: manual |
| Share of documents processed successfully | 1 - (documents in `failed` / documents uploaded), from `documents_by_status` | Product |

Financial metrics (§14).

| Metric | Formula or definition | Source |
|--------|-----------------------|--------|
| AP labor hours | Hours spent on invoice processing in the period | Manual log, baseline and after |
| Loaded hourly labor cost | As defined by the customer (state the components) | `[customer to verify]` |
| Cost per invoice processed | (Labor hours x loaded hourly cost + platform, AI and other direct costs) / invoices processed | Manual and product counts |
| Late-payment fees, duplicate payment incidents, early-payment discounts captured | Verified amounts and counts | `[customer to verify]` from accounting and bank records. The product's duplicate exceptions show duplicates **caught before approval**; they are not payments avoided unless the customer confirms the invoice would otherwise have been paid |
| Spend variance and budget overruns | Exposure vs budget per project and cost code | Product: project spend report (only for projects whose budgets were loaded) |
| Software and AI operating costs | Subscription, hosting and support; AI tokens x the provider's price at reporting time | Customer and vendor finance. Product: tokens (`ai_prompt_tokens`, `ai_completion_tokens`), `ai_calls` |

Calculations from `CLAUDE.md` §14:

```text
Potential labor capacity value
  = (Baseline hours - Post-automation hours) x Loaded hourly labor cost

Net operational benefit
  = Measured labor capacity value
  + Verified avoided costs
  + Verified incremental margin
  - Platform and implementation costs
```

Rules for using them:

- Both hour totals cover the same invoice volume, or are normalized per invoice and then scaled
  (state which).
- "Verified" means confirmed from the customer's own records, not produced by the platform.
- For sales or revenue effects use **incremental gross margin**, never gross revenue.
- Do not equate capacity value with eliminated headcount or cash savings.
- If volume changed materially between baseline and pilot, report per-invoice figures and the
  volume change.
- Report the interval, sample sizes and any period with fewer than 5 records as "not enough data".

## 5. Case-study template

Fill in only after the pilot. Delete any section that has no evidence. Do not carry numbers from
the demo organization or from this document into it.

---

### Case study: [customer name, with the customer's written approval to publish]

**Pilot scope.** Organization size [to be measured]. Projects in scope [to be measured]. Roles
using the platform [to be measured]. Pilot period [to be agreed]. Share of invoices handled in the
platform [to be measured]. Providers used (AI, accounting, email) [to be recorded].

**Method.** Baseline window and sampling [to be agreed]. Post window [to be agreed]. How effort was
logged [method]. Definitions: as in `docs/ROI_MEASUREMENT.md` §4, with deviations listed here:
[none or list].

#### A. Measured results (reported by the platform or by our own measurements)

Each row names the report, the window and the number of records.

| Metric | Baseline | Pilot | Source and window | n | Notes |
|--------|----------|-------|-------------------|---|-------|
| Invoices received per month | [to be measured] | [to be measured] | [report, window] | [n] | |
| Receipt-to-approval time, median hours | [to be measured] | [to be measured] | `receipt_to_approval`, [window] | [n] | |
| Approval decision time, median hours | [to be measured] | [to be measured] | `approval_decision_time`, [window] | [n] | |
| Requisition to draft PO, median hours | [to be measured] | [to be measured] | `requisition_to_po`, [window] | [n] | |
| Invoices with at least one exception, % | [to be measured] | [to be measured] | `exception_rate`, [window] | [n] | |
| Approved with no exception, % | [to be measured] | [to be measured] | `touchless_rate`, [window] | [n] | Not the same as "no human involvement" |
| Extractions sent to review, % | not applicable | [to be measured] | `extraction_review_rate`, [window] | [n] | |
| Hands-on minutes per invoice | [to be measured] | [to be measured] | time log, [sample] | [n] | |
| AI use | not applicable | [to be measured] calls, [to be measured] tokens | processing performance | [n] | Cost: [to be calculated from the provider's price list dated ...] |

#### B. Customer-verified figures (confirmed from the customer's own records)

Each row names who verified it and from which record. Leave empty if not verified.

| Figure | Value | Verified by | Source record | Date |
|--------|-------|-------------|---------------|------|
| Loaded hourly labor cost | [customer to verify] | [name, role] | [payroll or finance record] | [date] |
| Late-payment fees, baseline period vs pilot period | [customer to verify] | | | |
| Duplicate payment incidents | [customer to verify] | | | |
| Early-payment discounts captured | [customer to verify] | | | |
| Platform and implementation costs | [customer to verify] | | | |

#### C. Result type (select what applies; do not blur them)

| Type | Evidence | Amount |
|------|----------|--------|
| Time saved (hours) | Measured results above | [to be measured] hours |
| Capacity recovered (hours x loaded rate) | Formula in §4 | [to be calculated] |
| Actual payroll reduction | Customer payroll records only | [customer to verify], or "none" |
| Avoided future hiring | Customer's hiring plan, documented before the pilot | [customer to verify], or "not claimed" |
| Revenue or margin improvement | Verified incremental gross margin | [customer to verify], or "not claimed" |

Net operational benefit (§4 formula, using only rows from A and B): [to be calculated].

#### D. Projections (clearly labelled; not achieved results)

Projections are optional and must not appear in headlines or be mixed into sections A to C.

| Projection | Assumptions (each stated) | Basis | Label |
|------------|---------------------------|-------|-------|
| [e.g. effect at a different invoice volume] | [assumptions] | [which measured figures it scales] | **Projection, not a measured result** |

#### E. Limitations

Sample sizes and sampling method; periods with insufficient data; share of volume outside the
platform; changes in staffing or volume; differences between baseline and pilot definitions;
elapsed time versus effort; any figure the customer did not verify; known product limits
(no payment tracking, no credit notes, no OCR for scans).

#### F. Sign-off

Prepared by [name] on [date]. Customer reviewed and approved the figures in B and the text in this
study: [name, role, date].

---

## 6. Checklist before any number leaves the team

- Every figure is in exactly one of: measured, customer-verified, or projection.
- Every measured figure names its report or log, window, and sample size.
- No demo or seed data appears in customer results.
- No figure is labelled "savings" unless the customer verified the avoided cost.
- Capacity value is not described as headcount reduction or cash.
- Revenue effects use verified incremental gross margin.
- "Approved with no exception" is not described as automation or straight-through processing.
- The customer has approved the case study text before external use.
