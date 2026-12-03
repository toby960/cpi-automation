# Demo Guide

A scripted 15 to 20 minute walkthrough of the construction procure-to-pay story (CLAUDE.md section
12.1) using the seeded data.

**All data is fictional and all results are simulated.** The company, people, suppliers, documents,
and amounts are made up. Email and accounting are mocks. Nothing here is a customer outcome, a
measured saving, or a claim about real performance. No payments are made.

## Before you start

1. Follow the setup in [ADMIN_GUIDE.md](ADMIN_GUIDE.md) section 1: `make db-up`, `make install`,
   `make migrate`, `make seed`, then `make api`, `make worker`, `make web`.
2. Open `http://localhost:5173`. The default `LLM_PROVIDER=mock` is fine; no API key is needed.
3. Start from a clean seed (see "Reset the demo" below) if anyone has clicked through the demo
   before. The script assumes the seeded states described here.
4. Use separate browser windows or private windows for different users, or sign out and in between
   steps.

### Demo accounts

Password for all accounts: `demo-password-2026`, unless `SEED_DEMO_PASSWORD` was set when seeding.

| Role | Email | Used for |
|------|-------|----------|
| Site Supervisor | sam.site@abc-construction.example | Requests, receiving (assigned to Downtown Office Building only) |
| Procurement Manager | priya.procurement@abc-construction.example | RFQs, quotes, POs |
| Project Manager | morgan.pm@abc-construction.example | Approvals (manages Downtown and Westside) |
| AP Specialist | alex.ap@abc-construction.example | Invoices, exceptions, export |
| Finance Controller | frank.finance@abc-construction.example | Second approval, variances, mappings |
| Owner | olivia.owner@abc-construction.example | Overview, owner-level steps |
| Auditor | ari.auditor@abc-construction.example | Read-only view |
| Administrator (second tenant, Summit Builders) | casey.admin@summit-builders.example | Tenant isolation check |

Record numbers use the current year and are assigned in seed order. The numbers below assume the
seed ran in 2026. If you seeded in another year, the prefix changes (for example `PO-2027-0001`);
use the order and vendor to identify records.

### What the seed contains

| Record | State after `make seed` |
|--------|-------------------------|
| REQ-2026-0001 | 100 W14x30 steel beams, Downtown Office Building, requested by Sam, approved by Morgan, RFQ sent to ABC Steel Supply, Prairie Steel Fabricators, Lakeshore Structural Metals, three quotes entered, **none selected yet** |
| REQ-2026-0002 | Submitted by Sam, waiting for approval (wire) |
| REQ-2026-0003 | Needs information (concrete; Priya asked about pour date) |
| REQ-2026-0004 | Draft by Sam (plywood) |
| REQ-2026-0005 | Rejected by Olivia (duplicate concrete request) |
| PO-2026-0001 | ABC Steel Supply, 100 W12x26 beams at $120 = $12,000, Downtown. Sent and acknowledged. Deliveries of 40 and 35 accepted: **75 of 100, 25 remaining**, status Partially received |
| PO-2026-0002 | Metro Concrete, 60 cy of ready-mix at $165, fully received |
| PO-2026-0003 | Northstar Lumber, $6,745, Pending approval (Riverside) |
| PO-2026-0004 to 0006 | BuildPro wire (20 of 20 received), ABC fencing (30 of 30), Prairie HSS tube (20 of 40) |
| INV-ABC-1048 | $12,000 for 100 beams against PO-2026-0001. **Exception: 25 units billed beyond the 75 accepted** |
| INV-MCM-2201 | $9,900, clean, Pending approval (project manager, then controller) |
| INV MCM 2201 | Same vendor, number written with spaces, same amount. **Suspected duplicate** exception |
| INV-BPE-3310 | $4,400, 20 rolls at $220 vs PO price $210. **Price variance** (about 4.76%, tolerance 2%) |
| INV-ABC-1051 | $2,550, approved by Morgan, **exported to the mock accounting system** with a `MOCK-BILL-...` reference |
| INV-PSF-0907 | $1,900 for 20 of 40 tubes, approved and **Ready for export** |
| INV-CPS-5520 | $2,560 Citywide Plumbing, **no PO** (exception; no PO is guessed) |
| INV-LR-118 | $1,450 Lakeview Equipment Rentals, unknown vendor and no PO |
| **Finished lifecycle chain** | A second beams requisition, "Level 4 framing" (notes marker `seed:story-complete`; its number depends on seed order, typically REQ-2026-0006, so check the Requisitions list), with 3 quotes, the recommended ABC quote selected, its PO approved by Morgan and Frank, sent and acknowledged (ACK-ABC-7781), deliveries of 40 and 35, **INV-ABC-2050** (100 beams, extracted by the mock provider) with a 25-unit exception, a clarification e-mail to the supplier, then **rejected as superseded**, and **INV-ABC-2050-R** (75 beams, $9,000) matched, approved by PM and controller, and **exported** to mock accounting |
Quote prices on REQ-2026-0001: ABC Steel Supply $120.00 each, 7 days, Net 30; Prairie $114.00, 21
days, Net 30; Lakeshore $126.00, 5 days, Net 60. Needed-by is 14 days after the seed ran, so
Prairie is cheapest but late. By the stated rule (cheapest eligible on-time quote) the system should
recommend ABC Steel Supply; confirm on screen.

The live starting points (REQ-2026-0001, PO-2026-0001, INV-ABC-1048) are separate from the finished
chain. REQ-0001 asks for W14x30 beams while PO-2026-0001 is for W12x26, so converting REQ-0001 does
not produce PO-2026-0001. The finished chain is the continuous story: use it to show the whole
lifecycle without clicking through it live.

Approved bills in AP aging total $13,450.00 after seeding (INV-ABC-1051 $2,550, INV-PSF-0907
$1,900, INV-ABC-2050-R $9,000).

## Script

Times are approximate. "Who" is the account to be signed in as.

### 1. Orientation (1 min) - Owner

1. Sign in as Olivia. Point out the amber **Demo data (fictional)** badge.
2. On **Overview**, show Accounts payable tiles (for example **In exception**, **Awaiting approval**,
   **Approved, not exported**), **Open exceptions by severity**, and **Project spend vs budget**.
   Every figure is a database query, not an estimate.
3. Say up front: AI is used only to read documents (rules first). Matching and approvals are fixed
   rules. People make every financial decision.

### 2. Material request (2 min) - Site Supervisor

Story steps 1 to 2.

1. Sign in as Sam. The menu is short: no vendors, invoices, or reports.
2. **Requisitions** > new request (**Request materials**). Choose project **Downtown Office
   Building**, **Needed by**, **Deliver to**, a **Catalogue material** (W14x30 steel beam), quantity
   100, and select **Save request**, then **Submit for approval**.
3. Show the rule-based hints ("These checks are rule-based (no AI)"). Open REQ-2026-0004 (draft) to
   show the **Needed before submitting** box if it appears.
4. Note: Sam cannot approve their own request.

### 3. Sourcing and quote comparison (3 min) - Procurement Manager

Story steps 3 to 5.

1. Sign in as Priya. Open **REQ-2026-0001**.
2. Show the **RFQs** card (sent to three suppliers; email is a mock, nothing delivered) and the
   three quotes.
3. Show **Quote comparison (calculated by the system)**: total for the needed quantity, delivery,
   **On time?**, terms, issues, and the **Recommended** tag with reasons.
4. Select **Select** on the recommended quote and confirm. (To show the guard rail: selecting a
   different quote first requires a **Reason**.)
5. Select **Create draft purchase order**. The page links to a draft PO that still needs approval.
   AI was not used anywhere in this step.

### 4. PO approval and sending (2 min) - Procurement, Project Manager, Controller

Story steps 6 to 8.

1. As Priya, open the new draft PO (about $12,000) and select **Submit for approval**.
2. Show that Priya cannot approve it (the **Approval** card says why).
3. Sign in as Morgan > **Approvals** > **Waiting for me** > open the PO > **Approve**. The policy
   for $5,000 to $14,999.99 needs the project manager, then the controller.
4. Sign in as Frank > **Approvals** > **Approve**.
5. As Priya, select **Mark as sent** (this records it only; no real email), then **Vendor
   acknowledged**.
6. Optional: open **PO-2026-0003** (Northstar Lumber, pending). Show the policy version and steps.

### 5. Receiving (2 min) - Site Supervisor

Story step 9. Use a phone-width browser window.

1. Sign in as Sam. Open **Deliveries**: seeded deliveries against PO-2026-0001 (40, then 35).
2. Open **PO-2026-0001**. In **Lines and receiving**: Ordered 100, Accepted 75, Remaining 25. Open
   **Deliveries** on the PO for the history.
3. Show the **Record a delivery** form without submitting yet (**Delivered**, **Accepted**,
   **Damaged**, **Rejected**, **Condition notes**, **Confirm delivery**). You will submit it in step
   8 to resolve the exception.

### 6. Invoice document intake (2 min) - AP Specialist (optional live upload)

Story steps 10 to 11. Requires `make worker` running.

1. Sign in as Alex > **Documents**. Choose a fictional fixture from `frontend/e2e/fixtures/` (for
   example `fictional-invoice-missing-number.pdf`), type **Invoice**, **Upload**.
2. Open the document. The extractor found fields from the PDF's text layer (rules, no AI call);
   **Not found** marks the missing **Invoice number**. Type one, then **Accept extraction**.
3. To show document safety, upload `fictional-invoice-injection.pdf` instead: the page flags
   "Possible prompt-injection text in document" and nothing is approved.

Caveat: those fixtures reference PO-2026-0082, which does not exist in the seed. If you select
**Create invoice**, matching will raise a "PO not found" exception. Do that only to illustrate that
the system does not invent a PO; the main story uses the seeded invoices below. Uploading these
creates extra records (see reset).

### 7. The quantity exception (3 min) - AP Specialist

Story steps 11 to 14.

1. As Alex, **Invoices** > **INV-ABC-1048**. Status: Exception.
2. Show **Match evidence (calculated by the system, not the AI)**: Ordered 100, Accepted 75, Billed
   now 100, Over 25. The exception card says 25 units over, with the amount at risk and **Next
   step**.
3. Select **Request clarification from supplier**: a template-drafted e-mail (no AI) appears with
   **To**, **Subject** and **Message** you can edit. **Send to supplier** goes through the mock e-mail
   provider, so it appears under **Messages to supplier** but nothing is delivered. The exception
   becomes Waiting external and still blocks approval. (**Assign to** can also give it an owner.)
4. Point out the options: AP can resolve with **Resolved externally** but cannot **Accept variance
   (finance)**; that needs Frank. Do not accept it here; the story clears it by fixing the cause.

### 8. Resolve and re-match (2 min) - Site Supervisor, AP Specialist

Story steps 15 to 17.

1. As Sam, **PO-2026-0001** > **Record delivery**. Enter **Delivered** 25 on the line and select
   **Confirm delivery**. The PO now shows accepted 100.
2. As Alex, open **INV-ABC-1048** and select **Re-run matching**. The quantity exception clears
   automatically ("cleared by rematch"), the status becomes **Pending approval**, and an approval
   request opens. (The other path in the story, a corrected 75-beam invoice from the supplier,
   would be entered as a new invoice.)

### 9. Approval (1 min) - Project Manager, Controller

Story step 18.

1. As Morgan, **Approvals** > **INV-ABC-1048** ($12,000) > **Approve**. As Frank, approve step 2.
2. Show that Alex cannot approve it (Alex created and edited it).
3. Optional unauthorized attempt: sign in as Sam; Approvals is not even in the menu, and the server
   refuses direct calls.

### 10. Accounting export (2 min) - AP Specialist

Story step 19.

1. As Alex, open **INV-ABC-1048** > **Accounting export** card: lines, cost code 05-120, GL account
   5050, total. Select **Prepare for export**, then **Export to accounting**.
2. The export runs in the background worker (keep `make worker` running). The status becomes **Exported** with a `MOCK-BILL-...` reference once the mock provider confirms. Say it is a mock ledger.
3. Open **INV-ABC-1051** for an already exported example, and **INV-PSF-0907** for one waiting at
   **Ready for export** (export it, or leave it as is).
4. Open **Accounting**: **Export history**, and **Mappings** (cost code 31-000 Earthwork is
   deliberately unmapped, to show a blocker).

### 11. Other exceptions (2 min) - AP Specialist, Finance Controller

1. **Exceptions** list, largest amount at risk first. Open:
   - **INV-BPE-3310**: price variance, PO $210 vs invoice $220 (+4.76%, tolerance 2%). As Alex, note
     that accepting is a finance action. As Frank, **Accept variance (finance)** with a note; or leave
     it for the supplier to correct.
   - **INV MCM 2201**: suspected duplicate of INV-MCM-2201. It may also show a quantity exception
     because the first invoice already billed the 60 units; confirm on screen. Options include
     **Confirm duplicate (rejects this invoice)**, which keeps the record and rejects it. Nothing is
     deleted, and a rejected duplicate cannot be exported.
   - **INV-CPS-5520** and **INV-LR-118**: no PO and (for LR-118) unknown vendor. The system does not
     guess; **Fix vendor / purchase order** or finance can **Approve as non-PO invoice (finance)**.

### 11b. The finished lifecycle (2 min) - Finance Controller or Auditor

1. Open the "Level 4 framing" requisition (find it in **Requisitions**), then its PO, and open the
   PO's **Audit timeline** card: requisition, quotes, selection, approvals, sending, acknowledgement,
   deliveries.
2. Open **INV-ABC-2050-R** and its **Audit timeline**: matched, approved, exported to the mock
   system. Open **INV-ABC-2050** to see the rejected original and the supplier message.

### 12. Reports and wrap-up (2 min) - Finance Controller, Auditor

Story step 20.

1. As Frank, **Reports**: **AP aging** (as-of date, include-exported checkbox), **Project spend**
   (budget, committed, exposure), **PO fulfillment** (PO-2026-0001: ordered 100, received, remaining),
   and **Download CSV**. Note "Not enough data" on rates with few records: the seed is small.
2. Return to **Overview**: figures reflect what you changed.
3. Sign in as Ari (Auditor): the same pages with no action buttons.
4. Optional isolation check: sign in as Casey (Summit Builders); none of ABC's data appears.
5. As Frank or Ari, open **Audit log** (filter **Record type** or **Action starts with**, expand **Details**), and show the **Audit timeline** card at the bottom of INV-ABC-1048 or PO-2026-0001. Be candid about gaps: no payments, no real e-mail delivery or accounting, no supplier portal, no PO PDF or dispatch, no credit notes or void, no OCR.

## Where AI, rules, and people appear

| Moment | AI | Rules | Person |
|--------|----|-------|--------|
| Reading an uploaded invoice | Only if enabled and rules fell short; default demo uses a mock | Text-layer reader, arithmetic checks | Reviews and accepts |
| Quote comparison and recommendation | No | Yes | Selects the quote |
| PO and invoice routing | No | Approval policy | Approves |
| Matching, duplicate, price, quantity | No | Yes | Resolves exceptions |
| Accounting export | No | Mapping checks, idempotency | Prepares and exports |

## Reset the demo

Seed data is safe to rerun but **does not restore** records you changed (approvals, deliveries,
exports, uploads). `make e2e` no longer touches the development database. For a pristine demo, use
the separate e2e database, which the reset script drops, recreates, migrates, and seeds. It refuses
any database name not ending in `_e2e`.

```bash
make db-up
cd backend && uv run python -m app.seed.e2e_reset      # recreates construction_ops_e2e
cd ..
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5433/construction_ops_e2e make api
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5433/construction_ops_e2e make worker
make web
```

Run the API and worker in separate terminals with the same `DATABASE_URL`. Rerun the reset command
to start over.

Uploaded files go to the shared `storage` directory and are not removed by a reset. Delete that
folder's contents only if you also want to discard demo uploads. `make db-down` only stops Postgres;
`make seed` only adds missing records.

## Things to avoid saying

- Do not describe any figure on screen as a customer result or a time or cost saving. The numbers
  are seed data.
- Do not say suppliers were emailed, bills reached an accounting system, or payments were scheduled.
  None of that is real in this build.
