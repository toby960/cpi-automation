# Pilot Onboarding Checklist

For taking a real contractor from signed pilot agreement to go-live. It reflects what the product
**actually does today** (verified against the code), including gaps that need engineering work or a
manual workaround before a real customer can use it. Items marked **GAP** are not available in the
current build.

Placeholders: `[to be agreed]` for decisions with the customer, `[customer to verify]` for facts
only the customer can confirm. No thresholds or targets are invented here.

Related documents: `APPROVAL_POLICIES.md`, `ROI_MEASUREMENT.md`, `TEST_PLAN.md`,
`AI_GUARDRAILS.md`, `INTEGRATIONS.md`, `REPORTING.md`, `ARCHITECTURE.md`, `ADMIN_GUIDE.md`,
`USER_GUIDE.md`.

## 0. Readiness summary (read first)

The product is a working demo built on fictional data. Phase 10 hardening work has landed in part
(audit API and timelines, member and password management, an audited settings API, security headers, shared rate limiting, backup and restore scripts, a
local load test, an accessibility self-check, an operations report), but a full security review and
pilot-environment checks are still open. Before a real contractor's data is loaded,
the items below must be resolved or consciously accepted in writing.

| Area | Current state | Needed before real data |
|------|---------------|-------------------------|
| Hosting | Only development assets exist: Docker Compose runs Postgres 16 locally. No production deployment manifests or TLS setup are in the repository. `GET /reports/operations` shows job, export and approval health inside the app, but there is no external monitoring or alerting. | Choose hosting; deploy API, worker, frontend and Postgres; TLS in front; backups. **GAP** |
| Document storage | Local filesystem only (`OBJECT_STORAGE_PROVIDER=local`). No S3-compatible adapter. | Encrypted, backed-up storage on the host, or build the S3 adapter. **GAP** |
| Organizations, users, roles and passwords | Available in the app: an owner or admin invites members (one-time link valid 7 days), changes roles and status (not their own; only an owner manages owners; the last active owner is protected; sessions are revoked on disable or role change) and issues password-reset links (24 hours). Users accept invitations, reset and change passwords (at least 12 characters). A signed-in user can create an organization and becomes its owner (`ALLOW_ORGANIZATION_SIGNUP`, default true; turn it off for a hosted pilot unless wanted). Links are shown once and **no e-mail is sent**: the administrator must deliver them. No MFA or SSO. | Decide how links are delivered and who administers; consider SSO or MFA. |
| Bulk data import | None. Projects, vendors, materials, cost codes and budgets are created one at a time through the UI or API. | Load by API script, or accept manual entry. **GAP** |
| Changing tolerances | `GET/PUT /organizations/current/settings` (the PUT needs `org:manage` and a reason, validates ranges, and is audited with before and after values and the new matching policy version). | Record the agreed values and the reason in the change log. |
| Email | The email provider is a mock: notifications are in-app only; RFQ and approval emails are recorded but not sent. | Set expectations, or build a real adapter. **GAP** |
| Accounting | Mock provider and CSV mode only. QuickBooks Online, Procore and Sage are not implemented. | Use CSV mode and import by hand, or build an adapter. |
| Data retention, export and deletion | No retention job, deletion or customer data export mechanism. | Agree the contract position; build if required. **GAP** |
| Backup and restore | `make backup` and `make restore-check` exist (`scripts/backup.sh`, `scripts/restore_check.sh`: dump, documents tarball, checksums; restore into a scratch database and compare row and trigger counts). Tested locally: 42 tables matched, append-only triggers present, schema `0010`. | Repeat on the pilot environment, and test restoring the application against the restored data. |
| Security, load, accessibility | Baseline security headers on every API response (HSTS only in staging or production; API docs disabled there); shared login and upload throttling in Postgres; a permission matrix in `PERMISSIONS.md` kept current by a test. A local load test (1,400 requests, 0 errors, p95 under the 500 ms budget on demo-size data) and an accessibility self-check of 20 pages (no contrast check) were run. | A full security review or penetration test, a load test on the pilot environment and data volume, and a contrast and screen-reader review are still open. **GAP** |
| Guides | `USER_GUIDE.md`, `ADMIN_GUIDE.md`, `DEMO_GUIDE.md` and `SECURITY_AND_PRIVACY.md` exist. | Review them against the pilot configuration. |

## 1. Scope and commercial decisions

- [ ] Pilot objectives and the metrics that will decide success are agreed (`ROI_MEASUREMENT.md`).
- [ ] Scope: which projects, which vendors, which document types, which workflows
      (requisition to PO, receiving, invoices, export). [to be agreed]
- [ ] Which users and how many are in the pilot. [to be agreed]
- [ ] Pilot start date, end date and exit criteria. [to be agreed]
- [ ] Whether the customer's current process runs in parallel during the pilot, and for how long.
      [to be agreed]
- [ ] Named customer owner, finance approver and technical contact.
- [ ] Written statement of what the platform does **not** do: it does not execute payments, change
      vendor bank details, store bank account numbers, or post to accounting without a human
      approving; it is not an ERP or ledger.
- [ ] Written statement of current limits: no credit notes (only positive-total bills are exported),
      no unit-of-measure conversion, single currency per PO and invoice with no conversion, no OCR
      for scanned documents.

## 2. Environment and configuration

- [ ] Hosting decided and a **separate pilot environment** created (not shared with the demo).
- [ ] `APP_ENV=production` (or `staging`): the app then refuses to start without a random
      `AUTH_SECRET_KEY` of at least 32 characters, and cookies are marked `Secure`.
- [ ] Secrets are in a secret manager or the host's environment, never in the repository. `.env` is
      not committed.
- [ ] Postgres 16 or newer with encryption at rest, restricted network access, and a distinct
      application role. Migrations run as a separate owner role (D-16); the audit table must be
      append-only for the application role (database trigger and revoked grants).
- [ ] `make migrate`-equivalent (`alembic upgrade head`) run on a clean database; migration `0001`
      to `0010` apply.
- [ ] Object storage location, encryption and backup defined (see section 0).
- [ ] The **worker process** is running (`python -m app.workers.runner`). Without it, no extractions
      complete, no exports run, and no approval reminders are sent. Alert if it stops.
- [ ] `RATE_LIMIT_STORE=database` (the default) so throttles are shared across API processes.
- [ ] TLS terminated in front of the API and frontend; `FRONTEND_URL` and `API_BASE_URL` set.
- [ ] Time zone and currency of the pilot organization set (`timezone`, `default_currency`; defaults
      are `America/Chicago` and `USD`). Reports and "overdue" use the organization time zone.
- [ ] `organizations.is_demo` is false for the pilot organization (the demo label disappears).
- [ ] No seed or demo data exists in the pilot environment. Do not run `make seed` there.
- [ ] Health checks wired: `GET /api/v1/health` and `GET /api/v1/health/ready`. An administrator reviews `GET /reports/operations` (Reports, Operations) daily for failed jobs, stuck jobs and unresolved exports.
- [ ] In staging or production the API serves no `/docs` or OpenAPI, and sends HSTS; confirm TLS is in place first.
- [ ] Audit log page and invoice or PO timelines are available to the right roles (`audit:read` for the full log).
- [ ] Logs reviewed: they carry request ID, organization ID and safe error codes, and must not contain
      invoice text. Log retention agreed.

## 3. Data to import

No importer exists. Choose manual entry, or a one-off script against the API under an owner or admin
session (so every change is audited). Keep the source spreadsheets out of the repository.

| Data | Fields the product needs | Notes and traps |
|------|--------------------------|-----------------|
| Organization | Name, legal name, time zone, currency | `POST /organizations` by a signed-in user (becomes owner; default approval policies are installed); name, legal name and time zone are editable later (`PATCH /organizations/current`). |
| Projects | `project_code` (unique per organization), name, project manager, status, dates, site address | Completed and archived projects reject new POs and requisitions. Assign every project manager and site supervisor to their projects: they see only assigned projects. |
| Cost codes | Code, name, category, active | Every PO line needs an active cost code before submission. |
| Cost code to GL account mapping | GL account per cost code | Stored in `cost_codes.external_mapping_json.gl_account`; exports are blocked without it. Edited by finance, owner or admin. |
| Project budgets | Amount per project and cost code, effective date | Budgets are versioned; a revision never overwrites history. Spend reports show only projects whose budgets were loaded. |
| Vendors | `vendor_code` (unique), legal name, display name, contact name, email and phone, remit-to address, payment terms, currency | New vendors must be made **active** and **approved** before POs or RFQs can use them. Invoice vendors are matched by an exact normalized name (suffixes such as LLC and Inc ignored) against legal or display name, and only when exactly one active vendor matches: make the legal or display name match how suppliers print it. RFQs need a contact email. Bank details and tax IDs are deliberately not stored. |
| Vendor to accounting mapping | The vendor's ID in the accounting system | Stored in `vendors.external_accounting_id`; required for export. |
| Materials | Code, name, category, default unit | Optional, but unique material codes improve invoice line mapping. Units must match exactly across PO, delivery and invoice (no conversion). |
| Open purchase orders | See below | **GAP: no import, and PO numbers are assigned by the platform** (`PO-<year>-<nnnn>`). |
| Open deliveries, open invoices | Not importable | Decide a cut-over date. |

### Open purchase orders: decide the cut-over rule `[to be agreed]`

Invoices are matched to a PO by exact PO number, and the platform issues its own numbers. Supplier
invoices for POs issued before go-live will carry the old numbers and will not match. Options:

1. Run the old POs to completion in the old process; use the platform only for POs issued after
   go-live. Simplest; the pilot period contains only new POs.
2. Recreate each open PO in the platform (new number, full approval and send steps, no historic
   receipts) and tell the supplier the new number. More work; goods already received before
   go-live must be recorded as deliveries after the new PO is approved and sent (the received time
   may be in the past), or the PO quantities must be reduced to what is still open.
3. Treat invoices on old POs as non-PO invoices (finance authority, separate approval route).
   Cheap but loses three-way matching for them.

Whichever is chosen, document it for AP so exceptions for unmatched legacy invoices are understood.

### Data quality checks after loading

- [ ] Counts agree with the source spreadsheets (projects, vendors, cost codes, budgets).
- [ ] No duplicate vendors that would make name matching ambiguous.
- [ ] Every active project has a manager and the right assigned people.
- [ ] Every cost code used in the pilot has a GL mapping; every pilot vendor has an accounting ID.
- [ ] The Overview shows counts that match the above (it reads straight from the database).

## 4. Users, roles and permissions

Map each person to one role. The role set is fixed:

| Role | Typical customer person | Can approve (when a policy names the role) |
|------|-------------------------|--------------------------------------------|
| Owner | Owner or CFO | Yes |
| Admin | IT or office administrator | **No.** Configures policies, mappings and reassigns approvals, but cannot decide financial items |
| Finance controller | Controller | Yes; accepts financial variances; manages mappings and budgets |
| AP specialist | AP clerk | **No.** Reviews extractions, corrects and matches invoices, resolves non-financial exceptions, prepares exports |
| Procurement manager | Purchasing lead | Yes (low tiers; requisitions) |
| Project manager | PM | Yes, only on assigned projects |
| Site supervisor | Foreman | **No.** Requests material and records deliveries on assigned projects |
| Auditor | Internal or external auditor | **No.** Read-only |

Checklist:

- [ ] Each named person is invited by an owner or admin (Members page): the one-time link (valid 7
      days) is delivered by the administrator through a channel the customer trusts, because the
      platform sends no e-mail. The person sets a password of at least 12 characters. Reissue
      expired links; issue reset links (valid 24 hours) when needed.
- [ ] At least two active owners exist, so the last-owner protection never blocks administration.
- [ ] Decide whether `ALLOW_ORGANIZATION_SIGNUP` stays on.
- [ ] Project managers and site supervisors are assigned to their projects.
- [ ] **Separation of duties is workable for the team size.** A person who created or corrected an
      invoice, or who reviewed its extraction, cannot approve it; one person cannot decide twice
      on a request; the PO creator and submitter cannot approve the PO. In a three-person AP and
      procurement team, check that enough eligible approvers exist for every tier (for example the
      owner is not the only possible approver at the top tier and on vacation).
- [ ] Backup approvers are named for each tier; delegation is possible by reassignment
      (`APPROVAL_POLICIES.md` §6).
- [ ] Someone is named to monitor the exception queue and the approval queue daily.
- [ ] Offboarding procedure: disabling a user or membership revokes access immediately
      (`test_disabling_user_invalidates_existing_session`, `test_disabled_membership_loses_access_immediately`).

## 5. Approval policy confirmation

The shipped policies are **demo defaults** (CLAUDE.md §5.6).

- [ ] Walk the customer's controller through the amount tiers and roles in `APPROVAL_POLICIES.md` §2.
- [ ] Record the customer's actual thresholds and approvers for: purchase orders, invoices with a PO,
      invoices without a PO, requisitions. [to be agreed]
- [ ] Edit or replace the policies (owner or admin; Settings, Approval policies, or the API), cover
      every amount range with exactly one intended policy, and deactivate defaults that do not apply.
- [ ] Decide whether any project, vendor or cost-category needs its own policy (project conditions
      are supported; budget variance, cost category and risk conditions are not).
- [ ] Decide the approval due time (`due_hours`, default 48 hours) and who receives escalations
      (active owners and finance controllers).
- [ ] Submit test items at each boundary (for example just below and at each threshold) and check the
      approvers shown. Keep the results.
- [ ] Controller signs off the final policy list (version numbers recorded).

## 6. Matching, receiving and extraction settings

Defaults, all to be confirmed `[to be agreed]` with the customer:

| Setting | Default | Meaning |
|---------|---------|---------|
| `matching.price_tolerance_pct` | 2 | Unit price may exceed the PO price by this percent; flagged only if it also exceeds the amount tolerance |
| `matching.price_tolerance_amount` | 0 | Absolute per-unit allowance |
| `matching.quantity_tolerance_pct` | 0 | Billed quantity may exceed accepted by this percent |
| `matching.rounding_tolerance` | 0.01 | Dollar tolerance for line and total arithmetic |
| `receiving.over_receipt_tolerance_pct` | 0 | Accepting more than ordered needs an override with a reason |
| `extraction.critical_threshold` | 0.90 | Minimum confidence on critical fields |
| `extraction.rounding_tolerance` | 0.01 | Extraction arithmetic tolerance |
| `AI_DAILY_CALL_LIMIT_PER_ORG` (environment) | 25 | Paid AI extractions per organization per UTC day |

Change values with `PUT /organizations/current/settings` (owner or admin, with a reason; ranges are validated and the change is audited with before and after values). Record the agreed values here.
The recorded policy version on each match (`matching.v1:<hash>`) shows which settings were used.

## 7. AI and provider decisions

### 7.1 Decisions

- [ ] **AI extraction on or off.** `LLM_PROVIDER=mock` keeps everything offline, but the mock only
      parses one labelled plain-text layout, so real invoices will mostly need manual entry.
      `LLM_PROVIDER=openai` requires `OPENAI_API_KEY` and `OPENAI_MODEL`. Decision and who signed it:
      [to be agreed].
- [ ] Image (vision) extraction: off by default (`OPENAI_IMAGE_EXTRACTION=false`). Enabling it sends
      page images, not only text. [to be agreed]
- [ ] Daily call cap (`AI_DAILY_CALL_LIMIT_PER_ORG`) and who is notified when it is reached.
      (Documents beyond the cap go to manual review with a rule-based draft.) [to be agreed]
- [ ] Model choice is a configuration value; `AI_GUARDRAILS.md` records one live smoke test with
      `gpt-5.4-mini` on fictional invoices only. Re-verify the chosen model before the pilot.
- [ ] Accounting mode: CSV (import by hand, then record the reference) or mock. QuickBooks Online is
      not implemented. [to be agreed]
- [ ] Email: mock only (in-app notifications). Confirm the customer accepts no outbound email, or
      schedule an email adapter. [to be agreed]

### 7.2 Data-processing considerations for sending documents to OpenAI

This is a checklist for the customer's legal and security review, not legal advice. Check the
**current** OpenAI terms and settings at decision time; do not rely on this document for them.

What the product sends, when OpenAI is enabled (`ai/providers/openai_provider.py`, `ai/prompts.py`):

- The document's extracted text (or the page image if image extraction is enabled), plus a fixed
  system prompt and the declared document type. No organization, user or record IDs, and no other
  tenant's data. Document text from different organizations is never combined in one request.
- The text is **not redacted**. Invoices and quotations can contain supplier names and addresses,
  contact names, emails and phone numbers, PO and job names (which may identify a customer's
  project), pricing, payment terms, remit-to details and sometimes bank or account information.
- The free rule-based extractor runs first; OpenAI is called only when it cannot produce a clean
  result and only within the daily cap. But that rule-based tier reads one labelled plain-text
  layout ("Label: value" lines and "Line: description | qty | unit | price | total" rows, shared with
  the mock provider). Real supplier layouts will often fail it, so do not assume many documents stay
  in-house. The actual share is reported (`extractions_by_provider`, `ai_calls`).
- The model's reply is untrusted input: schema-validated, arithmetic re-checked, and never able to
  approve, pay or change records.

Questions to settle `[to be agreed]` and record:

- [ ] Does the customer's contract with its suppliers, owners or clients allow sending these
      documents to a third-party processor? Are any projects excluded (government, security-sensitive)?
- [ ] OpenAI's current data usage, retention and training terms for API traffic; availability of
      zero data retention or regional processing; the data processing agreement and subprocessor
      list. [customer to verify against OpenAI's current documentation]
- [ ] Which API organization, project and key will be used; who owns the account and the bill;
      key rotation and storage (secret manager, not the repository).
- [ ] Whether documents with bank or account details must be excluded or redacted before sending
      (**GAP:** no redaction step exists).
- [ ] Whether the customer wants a per-project or per-vendor opt-out (**GAP:** only a global
      provider setting and a daily cap exist).
- [ ] Records of processing: the platform stores the extraction (`source_text`, extracted fields,
      provider, model, token usage) in its own database; agree its retention (**GAP:** no
      retention job).
- [ ] Incident notification route if the provider reports a problem.
- [ ] A written, dated approval from the customer before any real document is sent.

### 7.3 Accuracy check before relying on extraction

- [ ] Collect a labelled sample of customer-approved invoices and quotations (sample size
      `[to be agreed]`; enough to cover the main suppliers and layouts).
- [ ] Run them through the pipeline and record field-level accuracy for critical fields (vendor,
      invoice number, date, currency, total, PO reference) and line items.
- [ ] Tune `extraction.critical_threshold` from the result, and record the new value
      (`CLAUDE.md` §6.3). Keep the evidence; do not publish the accuracy as a product claim.

## 8. Accounting integration setup

- [ ] Export mode chosen per organization (Accounting page, finance or owner or admin): `csv` for a
      real pilot today.
- [ ] Vendor and cost-code mappings complete for pilot vendors and codes (section 3).
- [ ] Check the CSV columns against the accounting system's import template: `bill_number`,
      `vendor_ref`, `vendor_name`, `bill_date`, `due_date`, `currency`, `project_code`,
      `purchase_order_number`, `line_number`, `line_description`, `cost_code`, `gl_account`,
      `line_amount`, `tax_amount`, `shipping_amount`, `discount_amount`, `bill_total`,
      `idempotency_key`. The file is generic, not formatted for a specific product. [customer to verify]
- [ ] Procedure: download CSV (marks nothing exported), import, then record the reference the
      accounting system assigned on each invoice ("manual confirm"). Only then is the invoice
      `exported`.
- [ ] Agree who checks that an exported invoice has not already been keyed manually in the old
      process, because the platform cannot see the accounting system in CSV mode.
- [ ] Confirm that payments stay entirely outside the platform.

## 9. Security and privacy review items

Evidence available now (see `TEST_PLAN.md`): tenant isolation tests on every ID route, role and
permission tests, append-only audit log enforced in the database, redaction of sensitive keys in
audit and logs, upload checks (type sniffed from bytes, active PDF content refused, size and rate
limits), originals served only through an authenticated proxy, argon2id password hashing,
HttpOnly and SameSite cookies, a CSRF token on unsafe requests, login throttling, and an AI
prompt-injection defence with a deterministic second layer.

Review items for the customer and for us before go-live:

- [ ] Tenant isolation: re-run `integration/test_cross_tenant_routes.py` against the pilot build;
      confirm pilot data is in its own organization and no other tenant shares the database, or
      that the customer accepts a shared database with application-level scoping and composite
      tenant foreign keys (Row-Level Security is not implemented).
- [ ] Permission matrix reviewed by the customer's controller against their policy.
- [ ] Authentication: password policy, credential issue and rotation, session length
      (`SESSION_EXPIRE_MINUTES`, default 480), lockout behavior, and whether SSO or MFA is required (neither exists).
- [ ] File uploads: allowed types (PDF, PNG, JPEG), size limit (`DOCUMENT_MAX_UPLOAD_MB`, default
      25), and malware scanning (**GAP:** none; the checks are structural only).
- [ ] Encryption in transit and at rest for the database, document storage and backups.
- [ ] Backups taken and a **restore tested on the pilot environment** (the scripts were tested locally; see section 0). Record the restore time and the data lost.
- [ ] Retention and deletion of documents, extractions and audit logs; export of customer data on
      request (**GAP**). Note that audit logs are append-only by design.
- [ ] Logging: no invoice text, secrets or tokens in logs; who can read logs.
- [ ] Personal data inventory: user names and emails, supplier contact details, anything in
      documents. Confirm lawful basis and notices with the customer.
- [ ] Third parties: hosting provider, OpenAI (if enabled), email and accounting providers when
      added.
- [ ] Penetration test or an independent review, or a written risk acceptance (`CLAUDE.md` §13
      Phase 10: no known critical or high issues unresolved).
- [ ] Incident response contacts and a vendor-side process for suspected breach.
- [ ] No real customer data in the repository, test fixtures, tickets or chat.

## 10. Training

Materials: `USER_GUIDE.md` and `ADMIN_GUIDE.md` (check them against the pilot configuration) and
the workflows in `BUSINESS_WORKFLOWS.md`. Sessions per role `[to be agreed: duration and timing]`:

| Audience | Content |
|----------|---------|
| Site supervisors and project managers | Requesting materials (phone-friendly), recording deliveries (accepted, damaged, rejected, over-receipt override), approving only on their projects |
| Procurement | Requisitions, RFQs, quote comparison and what the recommendation means (advice, not an order), PO creation, change orders, acknowledgements |
| AP specialists | Upload and review of extractions (what the reasons mean), correcting data, matching results and evidence, exception queue, preparing exports, CSV and manual confirm |
| Controller and owner | Approval queue and delegation, accepting financial variances (and what that does to the audit trail), mappings, policy changes, reports |
| Administrators | Approval policies, mappings, user changes, how to read health and worker status |
| Everyone | What AI does and does not do; AI proposals are reviewed by a person; why an approval is refused (separation of duties); where to report problems |

Include a dry run with the ten scenarios in `TEST_PLAN.md` §4 using the customer's own copies of
documents.

- [ ] Training sessions held, attendance recorded.
- [ ] Quick reference sheet per role.
- [ ] Support route and response expectations during the pilot. [to be agreed]

## 11. Baseline measurement (before go-live)

This must be finished and signed off **before** go-live; it cannot be reconstructed afterward.

- [ ] Baseline worksheet created from `ROI_MEASUREMENT.md` §2 with the customer's controller.
- [ ] Baseline window and sampling agreed and recorded. [to be agreed]
- [ ] Time logs collected from AP and procurement staff; tally for manual supplier follow-ups started.
- [ ] Loaded hourly labor cost and current tool costs supplied and verified. [customer to verify]
- [ ] Historical records for cycle times, duplicates, late fees and early-payment discounts
      extracted from the customer's systems. [customer to verify]
- [ ] Customer signs off the baseline values and method.
- [ ] Reporting schedule agreed (for example weekly check, report at pilot end). [to be agreed]

## 12. Go-live criteria

All of the following, each with a named sign-off and date. Numeric acceptance levels are for the
customer to set `[to be agreed]`.

- [ ] Section 0 gaps are resolved or accepted in writing, with owner and date.
- [ ] Environment, backups (restore tested), monitoring and worker supervision in place.
- [ ] All pilot users provisioned, assigned to projects, and able to sign in.
- [ ] Master data loaded and checked (section 3). Cut-over rule for open POs applied.
- [ ] Approval policies confirmed and boundary-tested (section 5), with controller sign-off.
- [ ] Matching, receiving and extraction settings confirmed (section 6).
- [ ] Provider decisions recorded; if OpenAI is enabled, the written approval in section 7.2 is on
      file and the accuracy check in 7.3 meets the level the customer set `[to be agreed]`.
- [ ] Export procedure rehearsed end to end on a copy of real documents: upload, review, match,
      approve, prepare, download or export, confirm, and the customer's accounting system accepted
      the import.
- [ ] The ten scenarios in `TEST_PLAN.md` §4 pass on the pilot build, run by the customer's
      users.
- [ ] Automated test suite passes on the exact build being deployed (record the commit and the run).
- [ ] Security review items in section 9 closed or accepted in writing.
- [ ] Training completed (section 10).
- [ ] Baseline signed off (section 11).
- [ ] Support contacts, escalation path and the rollback plan (revert to the old process; export
      the data the customer wants to keep) are agreed and written down.

## 13. During and after the pilot

- [ ] Daily: worker running, queue and failed jobs checked, exception and approval queues owned.
- [ ] Weekly: review exceptions by type, extraction review rate, approvals overdue, adoption (share
      of invoices handled in the platform), and issues log.
- [ ] Record every manual workaround, because it is evidence of a product gap.
- [ ] At the end: run the measurements in `ROI_MEASUREMENT.md` §3, fill the case-study template
      with measured and customer-verified figures kept separate, and review it with the customer
      before any external use.
- [ ] Decide continue, extend, or stop; plan data return or deletion for the stop case
      (section 9, retention).
