# Product Overview

> Status: Phase 0 (discovery). Nothing described here is implemented yet.
> All company, user, vendor, and volume details are **fictional demo assumptions**.

## What it is

A multi-tenant **Construction Procurement & Accounts Payable Operations Platform**.
It is a coordination and control layer over the contractor's existing tools.
It connects material requests, supplier quotes, purchase orders, deliveries,
supplier invoices, approvals, and accounting export in one auditable workflow.

It is **not** an ERP, general ledger, construction PM suite, or payment system.
It does not execute payments in any planned release.

## The problem

Procure-to-pay records in a typical mid-sized contractor are scattered:

| Record              | Where it usually lives today              |
|---------------------|-------------------------------------------|
| Material request    | Text, phone, email, spreadsheet           |
| Supplier quotes     | Email attachments                         |
| Purchase order      | Accounting software or a spreadsheet      |
| Delivery evidence   | Paper ticket signed on site               |
| Supplier invoice    | Shared AP inbox                           |
| Approval            | Email reply                               |

Consequences: re-keying, slow approvals, overbilling and duplicate payments
that are hard to spot, weak audit trail, poor committed-cost visibility.

## Core control: three-way matching

Every invoice line is checked against:

1. **Purchase order:** what was authorized, and at what price.
2. **Accepted deliveries:** what the site actually accepted, summed across deliveries.
3. **Invoice:** what the supplier is billing, net of what was already billed.

Example: PO 100 beams; deliveries 40 + 35 = 75 accepted; invoice bills 100.
The system raises a 25-unit quantity exception and blocks approval. It never
silently approves the difference.

## Lifecycle supported

1. Requisition → 2. RFQ → 3. Quote comparison → 4. Purchase approval →
5. PO creation/dispatch → 6. Receiving → 7. Invoice intake & extraction →
8. Two/three-way matching → 9. Exception resolution → 10. Invoice approval →
11. Accounting export → 12. Reporting & audit.

The MVP covers steps 5–12 plus master data. Steps 1–4 (requisitions, RFQs,
quotes) come in Phase 7. See `IMPLEMENTATION_PLAN.md`.

## Personas

| Persona               | Key capabilities                                                     |
|-----------------------|----------------------------------------------------------------------|
| Org Owner / Admin     | Configure org, users, roles, policies, integrations. Admin ≠ approve-everything. |
| Finance Controller    | Review/approve invoices within authority; AP aging; vendor/accounting mapping. |
| AP Specialist         | Review extractions, resolve exceptions, prepare export. Limited approval authority. |
| Procurement Manager   | Requisition review, RFQs, quotes, POs, vendor comms.                 |
| Project Manager       | Assigned projects; approve within authority; confirm coding.         |
| Site Supervisor       | Material requests, delivery confirmation, photos. Assigned projects only. |
| Read-only Auditor     | View permitted records and audit history. No writes.                 |
| Supplier (future)     | Not in MVP; email-based interaction only.                            |

## Where AI is used, and where it is not

| AI assists (output is untrusted, validated)         | Deterministic code / humans decide            |
|-----------------------------------------------------|-----------------------------------------------|
| Classify and extract invoices, quotes, tickets      | All money, tax, quantity, tolerance arithmetic |
| Suggest vendor / PO / line-item candidates           | Approval policy evaluation and routing        |
| Normalize supplier and material descriptions        | Permissions, tenant scope, state transitions  |
| Draft supplier emails, summarize exceptions          | Duplicate final decisions, export/posting     |
| Answer read-only questions over authorized data     | Approvals, exception resolution, payments (out of scope) |

## Demo customer (fictional)

**ABC Construction Group**: about 45 employees, about 12 active projects, 35–50 vendors,
about 100 purchase requests and about 240 invoices per month. Demo projects: Downtown
Office Building, Westside Medical Center, Riverside Retail Development, North
Warehouse Expansion. All figures are configurable seed data, not facts about a
real company.

## How success is measured

Measured, not promised. Baseline before pilot, then compare: staff minutes per
invoice, receipt-to-approval time, straight-through match rate, exceptions per
100 invoices, % invoices with complete PO + receiving + approval evidence,
export failure / duplicate-export incidents. See `CLAUDE.md` §14.

## Source material

- `CLAUDE.md`: full engineering specification (authoritative).
- `Construction_Procurement_Invoice_Automation_Overview.docx`: stakeholder concept
  document. It is consistent with `CLAUDE.md` and adds no conflicting requirements.
