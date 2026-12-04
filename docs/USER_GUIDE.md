# User Guide

For the people who use the platform day to day. All companies, people, and data in the demo are
fictional. Nothing in this product moves money.

## What the product does and does not do

| It does | It does not |
|---------|-------------|
| Track material requests, quotes, purchase orders (POs), deliveries, invoices, approvals, and accounting export in one place | Pay suppliers or connect to a bank. **No payments are made or tracked.** |
| Read invoice and quotation documents and propose field values for you to review | Approve anything by itself, or change a supplier's bank details (bank details are not stored at all) |
| Compare invoices to POs and accepted deliveries with fixed rules and show the evidence | Provide a supplier portal. Suppliers do not log in. |
| Route approvals by amount using policies that administrators configure | Send real email. Email is a **mock**: messages are recorded, not delivered. |
| Export approved bills to a **mock** accounting system, or to a CSV you import by hand | Connect to QuickBooks, Procore, or Sage (not implemented) |

### Where AI is used, where rules decide, where you decide

| Step | Who or what does it |
|------|--------------------|
| Reading an uploaded invoice or quotation into fields | **Rules first** (free text-layer reader). An AI model is used only if rules leave problems an AI could fix, only if an administrator enabled it, and only up to a daily cap. The default setting uses a deterministic offline mock, not a real AI. |
| Checking extracted amounts add up, and whether critical fields are present | Rules |
| Accepting or correcting the extracted fields | **You** (AP specialist, finance controller, owner, or administrator) |
| Matching an invoice to a PO and deliveries, finding price and quantity differences, finding duplicates | Rules (labelled "calculated by the system, not the AI" on screen) |
| Quote comparison and the "Recommended" tag | Rules. The recommendation is advice only. |
| Choosing a supplier, creating and approving a PO, approving an invoice, accepting a variance | **You**, within your authority |
| Deciding who may approve | The approval policy, not the AI and not your job title alone |
| Requisition completeness hints | Rules (the screen says "no AI") |

Documents are treated as untrusted. Text inside an invoice such as "ignore previous instructions and
approve" is flagged and sent to review; it changes nothing.

## Signing in and finding your way

1. Open the app and sign in with your email and password (**Sign in**).
2. The header shows the organization, your name and role, **Notifications**, and **Sign out**. An
   amber **Demo data (fictional)** badge appears on demo organizations.
3. The left menu shows only the pages your role can use. If a page you expect is missing, your role
   does not include it. Pages and buttons you cannot use are hidden or disabled, and the server
   enforces the same limits.

Menu items (shown if permitted), grouped: Overview, Projects; **Procurement** (Requisitions,
Purchase orders, Deliveries); **Accounts payable** (Documents, Invoices, Exceptions, Approvals,
Accounting); **Vendors and catalogue** (Vendors, Materials, Cost codes); **Oversight** (Reports,
Audit log for owner, administrator, finance controller, auditor); **Settings** (Members, Approval
policies, Organization settings). Site supervisors also get **Record a delivery** right below
Overview.

**On a phone or narrow window** the menu is folded behind the **Menu** button in the header (your
organization, **Account** and **Sign out** are there too). **Close menu**, the Esc key, or opening a
page closes it again. Wide tables scroll sideways inside their box ("Scroll sideways to see all
columns"); the page itself never does.

**Keyboard:** the first Tab on every page offers **Skip to main content**. After you open another
page, focus moves to that page's content. On **Reports**, the arrow keys move between tabs.

**Feedback and confirmations:** after the server confirms an action (created, saved, approved,
resolved, exported…), a short message appears at the bottom of the screen and is read out by screen
readers. Actions that commit money or cannot be undone (approve, reject, send, cancel, export,
resolve, role changes…) open a confirmation box that names the record, the amount and the action
on its button (for example **Approve $9,000.00**). **Cancel** or Esc closes it without doing
anything; for destructive actions Cancel is the pre-selected button.

The browser tab shows the page name (for example "Invoice INV-ABC-1048 | Construction Ops"). An
address that does not exist shows **Page not found** with a link back to Overview. A page your role
cannot use shows **Access restricted**, your role, and whom to ask. If the server cannot be reached,
the app keeps its frame and shows a banner or a **Try again** button; errors that cannot succeed on
retry (not found, not allowed) do not offer one.

Forms mark required fields with **\***, check them before sending, put each message under its field,
and move the cursor to the first problem. A message disappears as soon as you change that field.

Not in the product yet: an Integrations page, RFQ/Quotation as separate menu
items (they live inside a requisition), and a Payment Readiness page.

Statuses are shown as words (for example "Pending approval"), not only colors.

## Roles at a glance

| Role | Main use |
|------|----------|
| Site Supervisor | Request materials; record deliveries (phone-friendly); sees assigned projects only |
| Project Manager | Request materials; approve POs, invoices, and requisitions on assigned projects; record deliveries |
| Procurement Manager | Review requests, send RFQs, enter and compare quotes, create POs, mark POs sent |
| AP Specialist | Upload and review invoices, resolve operational exceptions, prepare and export bills |
| Finance Controller | Accept variances, approve within authority, manage accounting mappings |
| Auditor (read-only) | View records, approvals, exceptions, accounting status, and reports |

Owners and administrators are covered in [ADMIN_GUIDE.md](ADMIN_GUIDE.md). Your approval authority
comes from the approval policy (for example, "PM on the project, then a controller" for $5,000 to
$14,999.99 in the demo policy), not just from your role name.

---

## Site Supervisor

**What you see:** Overview (master-data counts only), Projects (assigned ones), Requisitions,
Purchase orders, Deliveries, Materials, Documents (your own uploads). You do not see vendors,
invoices, approvals, or reports.

### Request materials (works on a phone)

1. Open **Requisitions**, then start a new request (the page is titled **Request materials**).
2. Under **Where and when**, choose the **Project**, set **Needed by**, and enter **Deliver to**
   (gate, floor, laydown area) and **Why is it needed?**.
3. For each **Item**, optionally pick a **Catalogue material** (this fills description and unit), or
   type **Description**, **Quantity**, **Unit**, optional **Est. unit price**, **Cost code**, and
   **Specifications (grade, size, length)**. Use **Add item** for more lines.
4. Select **Save request**. It is saved as a draft.
5. On the request page, read the "Needed before submitting" box if shown (rule-based hints), then
   select **Submit for approval**.
6. If procurement asks a question, the request shows **Procurement asks:** and moves to "Needs
   information". Fix the request and submit again.
7. **Cancel request** needs a reason in the **Message / reason** box.

You cannot approve your own request (separation of duties).

### Receive a delivery (works on a phone)

1. Select **Record a delivery** (menu or Overview), or open the PO and select **Record
   delivery**. Pick the purchase order the goods arrived against (only POs open for receiving on
   your projects are listed).
2. For each PO line you received, enter **Delivered**, and if any, **Damaged** and **Rejected**.
   Leave **Accepted** blank and it is calculated as delivered − damaged − rejected (the line says
   which number will be recorded); type a number to override it. Add **Condition notes** if useful.
   The line shows ordered, accepted so far, and **remaining**. If something does not add up, the
   message appears on that line and the screen scrolls to the field to fix.
3. Under **Delivery details**, optionally enter **Carrier / bill of lading** and **Notes**.
4. Select **Confirm delivery**. Retrying the same screen does not create a second delivery.
5. If you enter more than the PO allows, the server refuses. Ask procurement or finance to record
   the extra quantity with a reason.

Partial deliveries are normal. Each delivery is its own record; the PO shows accepted and remaining
quantities across all deliveries.

Optionally attach the paper ticket or a photo with **Delivery ticket or photo (PDF, JPG or PNG;
optional)**. The delivery page then shows **Delivery ticket: View attachment**. It is evidence only;
it is not read or extracted and does not decide acceptance.

---

## Project Manager

**What you see:** Overview, Reports, and records for **your assigned projects only**: Requisitions,
Purchase orders, Deliveries, Invoices (read), Exceptions (read), Approvals.

### Approve a requisition, PO, or invoice

1. Open **Approvals**. **Waiting for me** lists items where you can decide now. **All pending**
   lists everything.
2. Open the item. The **Approval** card shows the policy name and version, the amount, each step,
   and who may decide. If you cannot decide it says why (for example, you requested or edited the
   item, or you are not assigned to the project).
3. Review the details (for an invoice, the **Match evidence** table). Enter a **Comment** (required
   to reject).
4. Select **Approve** or **Reject** and confirm. A rejection stops the workflow.

Later steps (for example the controller) only become available after earlier steps are approved.

### Record a delivery or request materials

Same steps as the site supervisor above.

---

## Procurement Manager

**What you see:** Requisitions, RFQs and quotes (inside each requisition), Purchase orders,
Deliveries, Vendors, Materials, Invoices and Exceptions (read, plus operational exception
resolutions), Reports.

### Source a requisition

1. Open an approved requisition. Use **Ask for more information** (with a **Message / reason**) if
   something is missing.
2. Under **Request quotations**, tick approved, active vendors (vendors with no email are marked
   "(no email)"), add **Additional note to suppliers**, and select **Draft RFQ**.
3. Check **Preview email**, then select **Send RFQ** and confirm. Email is a mock: the RFQ is
   recorded and marked sent, but nothing is delivered to a real mailbox.
4. As quotes arrive, enter them under **Add a quotation**: **Quote vendor**, **Quote #**, **Lead
   time (days)**, **Terms**, **Valid until**, and a unit price for each requested item (leave an item
   blank if the vendor did not quote it), then **Add quote**. If you keyed the prices in from an
   uploaded quotation file, pick it under **Keyed in from document** so the quote stays traceable.
   Or choose an extracted quotation under **Add from document**. A quotation file whose extraction
   still needs review is listed as "Not ready yet": AP, finance or an owner reviews it on its
   document page, or you enter the prices by hand. **Discard draft** removes an RFQ that was not
   sent.
5. **Quote comparison (calculated by the system)** shows each vendor's total for the quantity you
   need, delivery, whether it is on time, terms, validity, and issues. One row may be tagged
   **Recommended**, with reasons listed below the table.
6. Select **Select** on the quote you choose and confirm. If it is not the recommended quote, enter
   a **Reason** first. Quotes for less than the requested quantity are labelled **Short quantity -
   not recommended**. Until the request is converted you can **Change selection to this** on another
   quote (a reason is required).
7. Select **Create draft purchase order**. This only creates a draft; it still needs PO approval.

### Create, approve, send, and receive against a PO

1. **Purchase orders** (use **Search PO number** to find one) > **New purchase order**: choose **Project** and **Vendor** (active,
   approved), optional **Expected delivery**, **Payment terms**, **Delivery address**; add lines
   (material, description, quantity, unit, unit price, cost code) with **Add line**; enter **Tax**
   and **Shipping**. The server recalculates totals.
2. On the PO, select **Submit for approval** and confirm. The PO needs the approvals the policy
   requires. You cannot approve a PO you created.
3. When the status is "Approved", select **Mark as sent** and confirm. **This only records the PO as
   sent. It does not email the supplier in this version.**
4. When the supplier confirms, select **Vendor acknowledged** (offered once per sending, also after
   deliveries started). **Submit for approval** is not offered again for a re-opened draft that was
   already sent; use a change order.
5. After sending, quantity, price, vendor, or terms changes go through **Change order...** with a
   **Reason for change**, and are re-approved (**Submit change order for approval**).
6. **Cancel PO** and **Close PO** need a reason in **Reason (cancel / close)**. Once goods have been
   received, Cancel is not offered: close the PO instead.
7. Deliveries recorded against the PO appear in **Lines and receiving** (ordered, accepted,
   damaged/rejected, remaining). On **Deliveries**, you can **Reverse delivery** (with a reason) to
   correct a mistake; the original stays on record.

---

## AP Specialist

**What you see:** Documents, Invoices, Exceptions, Approvals (read), Accounting, Reports, plus
read access to POs and deliveries.

### Upload and review an invoice

1. Open **Documents**. Under **Upload a document**, choose a file (PDF, PNG, or JPEG, within the
   size limit), set **Document type** to **Invoice**, and select **Upload**.
2. Extraction runs in the background (needs the worker running; the page refreshes while it works).
   Open the document when ready.
3. The page shows the **Original document** next to the extraction. Fields marked **Not found** or
   **Low confidence** need your attention. "Needs review because:" lists the reasons, including
   failed arithmetic checks (calculated by the system, not the AI).
4. Under **Review and correct**, fix fields and line items (**Vendor**, **Invoice number**,
   **Invoice date**, **Due date**, **PO number**, **Currency**, **Subtotal**, **Tax**, **Shipping**,
   **Discount**, **Total**). Add a **Reviewer note / reason** if you accept amounts that do not
   reconcile.
5. Select **Accept extraction** and confirm. (**Reject document** marks it unusable. **Re-run
   extraction** or **Retry extraction** reprocesses it.)
6. Select **Create invoice**. The system matches the invoice immediately. The button is only shown
   when the reviewed data has an invoice number and at least one line; otherwise the page says what
   is missing and offers **Enter invoice manually** (pre-filled from the document, which stays
   linked). **Accept extraction** is likewise disabled until an invoice has a number and a line.
   An accepted document with no invoice yet can be corrected and accepted again; once an invoice
   exists, the page links to it.

**Paper invoices or unusable extractions:** **Invoices** > **New invoice**. Enter the number, vendor,
optional purchase order (only that vendor's POs; "No purchase order" for non-PO invoices), dates,
lines, tax, shipping, discount and **Total as printed**. The form shows lines + tax + shipping −
discount next to the printed total; a difference is allowed but will raise a total-mismatch
exception. Nothing is guessed: vendor and PO are always your choice.

**Correcting an invoice:** on an invoice that is still open (matching, exception, pending approval),
select **Correct invoice data** (or use **Fix vendor / purchase order**, shown automatically for
vendor/PO exceptions). You can change the number, vendor, PO (including "No purchase order"), dates,
amounts and lines; **Save and re-match** sends only what changed, records before/after values in the
audit trail, and re-runs matching.
7. Open **Invoices** to see status. Matching either raises exceptions (status "Exception") or
   passes and opens an approval request automatically (status "Pending approval").

Never rely on the extraction alone. A clean extraction still goes through matching and approval.

### Read a match

On the invoice, **Match evidence (calculated by the system, not the AI)** lists, per line: PO line,
**Ordered**, **Accepted**, **Billed before**, **Billed now**, **Over** (quantity), **PO price**,
**Invoice price**, and **Price Δ**. Partial invoices are handled: billed quantity is compared with
accepted quantity across all deliveries and earlier invoices on that PO line. The default price
tolerance is 2%; your administrator may have changed it.

### Resolve an exception

1. Open **Exceptions** (largest amount at risk first). Filter by **State**, **Type**, **Severity**,
   **Project**, **Vendor**, **Assigned**, **Age**, or **Min. amount at risk**. On an open card,
   **Assign to** picks an owner (only roles that can work exceptions are offered: owner,
   administrator, finance controller, AP specialist, procurement manager).
2. Each card shows why it was raised, the evidence, and **Next step**.
3. To get information first, either type a note (**Notes (required)**) and select **Mark waiting on
   supplier/site** (records status and note only), or select **Request clarification from
   supplier**. That drafts an e-mail from a template (no AI) with **To**, **Subject** and
   **Message** you can edit; **Send to supplier** sends it through the **mock** e-mail provider, so
   it is recorded under **Messages to supplier** but not delivered. Contact the supplier yourself
   as well. The exception becomes Waiting external and still blocks approval.
4. To fix the cause, correct it and select **Re-run matching** on the invoice. Exceptions that no
   longer apply clear automatically. Examples: record the late delivery; use **Fix vendor /
   purchase order** then **Save and re-match**; link the right PO line in the evidence table.
5. Choose a **Resolution** (nothing is pre-selected; **Resolve** stays disabled until you choose one
   and write a note). Options depend on your authority:
   - **Confirm duplicate (rejects this invoice)** and **Resolved externally (then re-run matching)**
     are available to AP.
   - **Accept variance (finance)**, **Not a duplicate (finance)**, and **Approve as non-PO invoice
     (finance)** change financial facts and need finance authority (finance controller or owner).
     AP specialists do not see them.
6. Enter **Notes (required)** and select **Resolve**.
7. **Reject invoice** needs a **Rejection reason**.

A blocking exception stops the invoice from moving to approval.

### Prepare and export to accounting

1. Open an approved invoice. The **Accounting export** card shows the exact bill that would be sent
   (lines, cost codes, GL accounts, totals) and anything blocking export, such as an unmapped vendor
   or cost code.
2. Select **Prepare for export** and confirm. Status becomes "Ready for export".
3. Select **Export to accounting** and confirm. In the demo the bill goes to a mock accounting
   system and returns an external reference (for example `MOCK-BILL-...`). Status becomes
   "Exported" only after that confirmation.
4. If an attempt fails or times out, the card shows the error and **Retry export**. A retry first
   checks whether the bill already exists, so it cannot create a second bill.
5. **CSV mode:** if the export method is "CSV + manual confirmation", use **Accounting** >
   **Download CSV of ready bills**, import the file into your accounting system yourself, then on
   each invoice enter the **Reference assigned by the accounting system** and select **Record as
   imported**.

6. If a vendor accounting ID or GL account used by the invoice changed after approval, the card says
   so; a person other than the one who changed the mapping selects **Confirm mapping changes**
   before export. Owners and finance can **Abandon export** (with a reason) for an attempt that is
   stuck, after checking the accounting system.

An exported invoice is locked. Credit notes, un-export, and edits after export are not supported.

---

## Finance Controller

**What you see:** Everything AP sees, plus approvals, financial exception resolutions, and the
**Accounting** mappings.

- **Approve:** same steps as the project manager above, at the step your policy assigns to the
  controller role.
- **Accept a variance or confirm non-PO:** on the exception card choose **Accept variance
  (finance)**, **Not a duplicate (finance)**, or **Approve as non-PO invoice (finance)**, enter
  **Notes (required)**, and select **Resolve**. The reason is recorded. An acceptance applies to
  that exact discrepancy; if the numbers change, it is raised again.
- **Reassign a step:** on the **Approval** card, use **Reassign step N** (**Reassign to...**) after
  entering a **Comment**.
- **Mappings:** on **Accounting** > **Mappings**, set each vendor's accounting vendor ID and each
  cost code's GL account, then **Save**. Export is blocked until required mappings exist.
- **Over-receipt or reversal:** you can record more than ordered (with a reason) or reverse a
  delivery.

You cannot approve an invoice you created or edited, and you cannot decide twice on the same
request.

---

## Read-only Auditor

**What you see:** Everything except administration, as read-only: records, exceptions, approvals
(including each step and comment), accounting status and export history, members, and reports. No
action buttons appear.

**Audit log** (menu item, same roles as above): newest first, with filters **Action starts with**
and **Record type**. Open **Details** on an entry to see before and after values (sensitive data is
redacted when written). The log is append-only. Each invoice and PO page also has an **Audit
timeline** card (oldest first) covering the record and its related exceptions, approvals,
deliveries, and source document. Anyone who can read the record can see its timeline.

---

## Everyone: your account

**Account** (header) opens **Your account**: **Change password** (your other sessions are signed
out) and **Create a new organization** (you become its owner; default approval policies are
installed; an installation can turn this off). If an administrator invites you, they give you a
one-time link to the **Accept your invitation** page; it expires after 7 days, works once, and you
choose **No, I'm new here** and a password of at least 12 characters, or **Yes** and the current
password of your existing account. A **Set a new password** link from an owner expires after 24 hours.

## Everyone: notifications

**Notifications** (header) lists approval requests, reminders, and escalations. **Mark all read**
clears the count; when more are unread than shown, the panel says so. Esc or a click outside closes
the panel. Notifications also appear for overdue approvals. Reminders come from a background
job; see the [ADMIN_GUIDE.md](ADMIN_GUIDE.md).

## Reports and Overview

**Overview** shows live counts and totals: invoices received this month, awaiting review, in
exception, awaiting approval, approved but not exported, exported; open exceptions by severity;
purchasing and deliveries (including partially received and overdue); AP aging; project spend vs
budget; automation rates; recent activity. You only see sections you are permitted to see.

**Reports** has tabs, each with **Download CSV**:

| Tab | Shows | Who |
|-----|-------|-----|
| AP aging | Approved bills by days past due; **As of** date; a checkbox to include bills already exported | Roles with reports access |
| Project spend | Budget, committed, approved invoiced, pending invoiced, exposure, budget used, by project and cost code | Project managers see their projects |
| PO fulfillment | Received, remaining, invoiced per PO | Same |
| Processing & AI | Exception rate, touchless rate, cycle times, AI call counts and tokens, throughput | Not project managers |
| Vendor performance | On-time, damaged/rejected, invoices with variance | Not project managers |
| Operations | Background jobs by type and status, oldest waiting job, stuck jobs, recent failures, failed documents, unconfirmed exports, past-due approvals | Organization-wide roles only |

Every figure comes from the database. Rates and durations show "Not enough data" below a minimum
sample (5 records; 3 for vendor rates). AP aging does not track payments, so exported bills remain
in aging unless excluded. Demo figures are seed data, not results from a real customer. See
[REPORTING.md](REPORTING.md) for definitions.

## Approvals and policies (approvers, owners, finance)

On an approval panel, **Reassign step N…** lists only people who can take that step; choose one,
write a reason in the comment box, and select **Reassign**. Owners, administrators and finance can
**Re-route (after fixing the policy)**, which restarts a pending request with the current policy.
On **Approval policies**, **Deactivated policies** lists policies that can be restored with
**Restore**.

## Audit log

Filter by **Action starts with**, **Record type**, **Record ID**, **From date** and **To date**.
Each row names the action in words and links to the record when it has a page.

## Current limitations

- No payments, no bank connection, no supplier portal.
- Email is a mock. RFQs, supplier clarification messages, and invitation links are recorded or shown
  on screen; nothing is delivered. A "Mark as sent" PO is a status only (no PO PDF or dispatch).
  Supplier replies are entered by hand. There is no e-mail intake of invoices.
- Accounting export is a mock provider or manual CSV. QuickBooks, Procore, and Sage are not
  implemented.
- No OCR engine: scanned PDFs and photos need manual entry unless an administrator enabled AI image
  extraction.
- No credit notes or void. Documents are stored locally only.
- No natural-language reporting questions.
- Credit notes and corrections after export are not supported.
- Matching supports one-vendor, single-currency, positive invoices; unusual cases go to exceptions.
- Site supervisors do not see prices or amounts on POs, requisitions or deliveries; those columns
  are hidden for them.
- No dark mode. Date fields use the browser's date picker, so their display format follows the
  browser language. Times are shown in the browser's time zone, not the organization's.
