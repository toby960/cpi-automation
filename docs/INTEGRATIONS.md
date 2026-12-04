# Integrations

Every external system sits behind an internal interface (CLAUDE.md §3.4). The core domain uses
canonical records; provider payloads stay inside adapters. Nothing below is connected to a real
external service: each adapter is a mock or a manual process until credentials and approval exist.

| Interface | Implementations today | Configured by |
|-----------|----------------------|---------------|
| `LLMProvider` | `mock` (tests, e2e), `openai` (optional; rules-first, capped; see AI_GUARDRAILS.md) | `LLM_PROVIDER`, `OPENAI_MODEL` |
| `ObjectStorageProvider` | local filesystem (private directory) | `OBJECT_STORAGE_PROVIDER=local` |
| `EmailProvider` | mock (records to `communications`, sends nothing) | `EMAIL_PROVIDER=mock` |
| `AccountingProvider` | `mock` push; `csv` manual mode | `ACCOUNTING_PROVIDER` (default for new orgs) and the Accounting page per org |

## Accounting (Phase 8)

### Canonical bill

`GET /invoices/{id}/export-preview` shows exactly what is sent:
`idempotency_key`, `bill_number`, `vendor_ref`, `bill_date`, `due_date`, `currency`,
`project_code`, `purchase_order_number`, `lines[]` (description, quantity, unit, unit price, amount,
cost code, GL account), tax, shipping, discount, total and a memo. Amounts are decimal strings.

### Required mappings

| Our record | Accounting field | Where it is stored |
|------------|------------------|--------------------|
| Vendor | Vendor ID in the accounting system | `vendors.external_accounting_id` |
| Cost code | GL (expense) account | `cost_codes.external_mapping_json.gl_account` |

A line's cost code comes from the invoice line, else from its PO line. Missing mappings block
"prepare" and are re-checked at export.

**Mapping changed after approval (TRIAGE decision 5, QA ACC-01).** The payload is rebuilt from the
current mapping at export time, so a change after approval would silently re-route the bill. The
audit trail is checked instead: if the vendor's accounting ID or the GL account of a cost code used
by the invoice changed after the invoice's `invoice.approved` event (or after its last
re-confirmation), preview shows the change, and prepare, export, manual confirmation and the CSV
refuse with 422 `accounting_mapping_changed`. Any user with export permission **other than the
person who changed the mapping** re-confirms by calling
`POST /invoices/{id}/prepare-export {"version": n, "confirm_mapping_changes": true}` (works on
`approved` and on `ready_for_export` invoices); the person who changed it gets 403. The confirmation
is audited as `invoice.mapping_change_confirmed` with each change (before, after, who changed it,
when) and the confirmer; the change itself is audited as `accounting.vendor_mapped`,
`accounting.cost_code_mapped` or a vendor/cost-code update. The first assignment of a missing
mapping (none -> value) is not treated as a change. Preview fields: `mapping_changed`,
`can_confirm_mapping`.

### Providers

| Capability | `mock` | `csv` | QuickBooks Online |
|------------|--------|-------|-------------------|
| Push bills | Yes (to `mock_accounting_bills`) | No | Planned |
| Find bill by idempotency key (reconciliation) | Yes | n/a | Planned (by `DocNumber` + vendor, or a stored request ID) |
| Manual confirmation of a reference | No (refused, to avoid double booking) | Yes | No |
| Credentials | None | None | OAuth 2.0 (client ID/secret, redirect URI); not configured |
| Health check | Static "mock" message | n/a | Planned |
| Payments | **Never** | **Never** | **Never** (out of scope) |

### Reliability

- **Idempotency:** one sync event per invoice, key `bill:{invoice_id}`, reused on every retry.
- **Reconciliation:** every attempt after the first asks the provider for a bill with that key
  before creating one (scenario 9).
- **Retry:** transient errors (timeouts, 5xx) leave the event `unknown` and the job retries with
  exponential backoff and jitter (5 attempts). Permanent errors mark it `failed` with a safe
  message, put the connection in `error`, notify the requester, and wait for a person to retry.
  Any other exception raised by the adapter is treated as transient (`unknown`), so an event is
  never left `sending` by a crash in the adapter (QA ACC-04).
- **Stuck or unresolved exports (QA ACC-04):** an event that is `pending`/`sending` with no queued
  or running job for 30 minutes (`STUCK_AFTER`, e.g. the worker died mid-attempt) is shown as
  `retryable`; a retry re-queues it and the worker reconciles before creating anything. An owner or
  finance controller can abandon an `unknown` or stuck export with a reason:
  `POST /invoices/{id}/export/abandon {"reason": "..."}` marks the event `failed` (audited as
  `accounting.export_abandoned`), which unblocks switching the export method (CSV) and manual
  confirmation. The idempotency key is kept, so a later automatic retry still finds a bill the
  provider may already hold. Before confirming by hand after abandoning, check the accounting system
  for a bill with that key or number. Preview field: `event.abandonable`.
- **No transaction held open:** the provider call happens between two short DB transactions.
- **Audit:** `accounting.export_requested · export_retried · export_attempt_unknown ·
  export_failed`, `invoice.ready_for_export`, `invoice.exported` (with attempts and whether the bill
  was found by reconciliation), mapping changes and provider changes.

### CSV mode

1. Accounting page → **Download CSV of ready bills**: one row per bill line for every invoice that
   is `ready_for_export` and still fully mapped. Downloading changes no invoice state.
2. Import the file into the accounting system by hand.
3. On each invoice, **Record as imported** with the reference the accounting system assigned. The
   invoice becomes `exported` and locked. The same mapping checks as an automatic export run first.
   A reference already recorded for another invoice of the organization (case-insensitive) is
   refused with 409 `external_reference_in_use` (QA ACC-03). References may contain spaces, `#` and
   non-ASCII letters (up to 100 characters); control characters and a leading `=`, `+`, `-`, `@`
   are refused.

**File format (QA ACC-02).** Columns: `bill_header, bill_number, vendor_ref, vendor_name, bill_date,
due_date, currency, project_code, purchase_order_number, line_number, line_description, cost_code,
gl_account, line_amount, tax_amount, shipping_amount, discount_amount, bill_total,
idempotency_key`. One row per bill line. The bill-level amounts (`tax_amount`, `shipping_amount`,
`discount_amount`, `bill_total`) are filled **only on the bill's first row** (`bill_header = Y`)
and blank on its other rows (`bill_header = N`), so summing any column gives correct totals. When
importing, take bill-level fields from the `Y` row and group lines by `bill_number` /
`idempotency_key`; `sum(line_amount) + tax + shipping - discount = bill_total` per bill.

Text cells that start with `=`, `+`, `-`, `@`, tab or carriage return are prefixed with `'` so
supplier text cannot run as a spreadsheet formula; plain signed numbers such as `-550.00` are left
as numbers.

### Limitations

- Positive bills only. Credit notes, un-export and edits after export are not supported yet (D-57).
- One accounting connection per organization.
- QuickBooks Online is not implemented. Adding it means a new `AccountingProvider` adapter
  (OAuth, rate limits, error translation, find-by-key), sandbox tests, and a credentials
  reference in `integration_connections.encrypted_credentials_reference`; no core changes.
