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
- **No transaction held open:** the provider call happens between two short DB transactions.
- **Audit:** `accounting.export_requested · export_retried · export_attempt_unknown ·
  export_failed`, `invoice.ready_for_export`, `invoice.exported` (with attempts and whether the bill
  was found by reconciliation), mapping changes and provider changes.

### CSV mode

1. Accounting page → **Download CSV of ready bills**: one row per bill line for every invoice that
   is `ready_for_export` and still fully mapped. Downloading changes no invoice state.
2. Import the file into the accounting system by hand.
3. On each invoice, **Record as imported** with the reference the accounting system assigned. The
   invoice becomes `exported` and locked.

Cells that start with `=`, `+`, `-`, `@`, tab or carriage return are prefixed with `'` so supplier
text cannot run as a spreadsheet formula.

### Limitations

- Positive bills only. Credit notes, un-export and edits after export are not supported yet (D-57).
- One accounting connection per organization.
- QuickBooks Online is not implemented. Adding it means a new `AccountingProvider` adapter
  (OAuth, rate limits, error translation, find-by-key), sandbox tests, and a credentials
  reference in `integration_connections.encrypted_credentials_reference`; no core changes.
