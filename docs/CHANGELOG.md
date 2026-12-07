# Changelog

## 2026-12-07: Edit a requisition after creating it

- The requisition detail page has an **Edit request** form for draft and needs-information
  requests. Before this, the "Needed before submitting" checklist (for example a missing delivery
  location) and procurement's "needs information" questions could only be answered by cancelling
  and re-creating the request, although `PATCH /requisitions/{id}` already existed.
- Requester or procurement only. Uses the existing version check and audit event (`requisition.updated`).
- Site supervisors edit header fields only: items stay read-only for them, because a line edit
  would erase the estimated prices hidden from their role.
- The create form and the edit form share one line-item editor. Requisition notes are now shown
  on the detail page.
- Fix: after a site supervisor submitted a requisition, the page showed "You do not have
  permission to perform this action". The approval panel loaded `GET /approvals/{id}`, which
  needs `approvals:read` (not granted to site supervisors, SEC-06). The panel now checks the
  permission first and shows a short note instead (requisition, purchase order and invoice pages).
- Question history: a **Questions** card on the requisition page keeps each procurement question
  with who asked, who resubmitted or cancelled, and which fields were changed in reply. Before,
  the question vanished on resubmission. Built from the audit log (no migration).
  `requisition.updated` now audits only fields that actually changed, with their previous values.

## 2026-12-04: QA round (5 testers, 5 fixers)

- Full QA pass (security, procurement, invoices, approvals/accounting/reports, UI/UX): ~124
  findings fixed or dispositioned, each fix with a regression test. Decisions D-73 to D-91
  ("TRIAGE decision N" in code comments refers to these decisions).
- Security: invites to existing accounts need that account's password (the link alone signed a
  person in, across tenants); reset links only by owners and only for single-organization users;
  only owners grant approval-authority roles; PDF active-content actions refused; concurrent owner
  changes and idempotent requests serialized; oversized numbers, NUL bytes, huge offsets, large
  bodies and database conflicts return clean 4xx (never 500).
- Procurement: sent POs can no longer fall back to an editable draft; short-quantity quotes never
  recommended; quote validation; budgets respect effective dates; site supervisors see no prices;
  vendor payment details owner/finance-only; PO editors cannot approve their revision.
- Invoices: PO locked during matching (no concurrent over-billing); corrections, rejections and
  delivery reversals re-match dependent invoices; approval re-validates the latest match; documents
  can no longer dead-end; closed POs, disputed deliveries, inactive vendors handled; field-level
  extraction validation; non-PO confirmer cannot approve.
- Approvals/accounting/reports: typed policy conditions; impossible policies refused; stuck
  requests can be re-routed; refused approvals audited on every approve route; policy changes
  notify owners/finance; mapping changes after approval need a second person; CSV totals no longer
  double-count; duplicate accounting references refused; stuck exports recoverable; organization
  timezone and value-based fulfillment in reports.
- UI: phone navigation menu, no sideways scrolling at 375 px, accessible confirmation dialog and
  success messages, form validation, page titles, 404 page, manual invoice entry and correction,
  manual quotes for multi-line requisitions, skip link, outage banner.

## 2026-12-03: Completion pass (gaps found after Phase 10)

- Migration `0011`: `account_tokens` (hashed single-use invitation and password-reset tokens).
- Members: invite (one-time link), role change, disable/re-enable, password-reset links, accept
  invitation, change own password, create an organization; owner protections; all audited.
- Organization settings page: details and audited, validated control settings (tolerances).
- Exceptions: project/vendor/age filters, assignment to eligible people, template-drafted supplier
  clarification e-mail through the outbox, message history.
- Receiving: delivery ticket or photo attached as evidence; shown on the delivery.
- Approval policies: create, deactivate, priority, due time, approvals needed per slot, PO/non-PO
  and vendor conditions, requisition policies listed.
- Demo seed: the complete §12.1 story as one linked chain (requisition to exported corrected
  invoice), alongside the live-demo starting points.
- Fixed: a duplicate upload revealed another user's document metadata to uploaders without
  `documents:read`; `.env.example` could not be sourced by a shell.
- Verified in a clean environment: fresh virtualenv from the lockfile, settings from `.env.example`
  only, empty database migrated and seeded twice, API and worker smoke-tested, frozen frontend
  install and build.

## 2026-12-03: Phase 10 complete (hardening and pilot readiness)

- Migration `0010`: `rate_limit_events` (shared, hashed rate-limit store).
- Security: security headers on all API responses; HSTS and no API docs in staging/production;
  login lockout and upload limits shared across API processes; tenant-checked `get_in_org` for
  polymorphic ids; generated permission matrix (docs/PERMISSIONS.md) with drift and invariant tests.
- Audit trail in the app: Audit log page, record timelines on invoices and POs, `GET /audit-logs`.
- Operations report: job queue health, recent failures, unresolved exports, overdue approvals.
- Bugs fixed: the approval policy editor dropped each step's approver count on save; the
  `vendor_approved` policy condition was never evaluated; the exception SLA comment said business days.
- Browser tests run on their own recreated database and ports (`make e2e`); new accessibility and
  audit-trail browser tests; CI gains an e2e job (not yet observed running: no remote).
- Operations tooling: `make backup`, `make restore-check` (tested), `scripts/load_test.py` (run).
- Documentation: SECURITY_AND_PRIVACY, PERMISSIONS, USER_GUIDE, ADMIN_GUIDE, DEMO_GUIDE,
  BUSINESS_WORKFLOWS, APPROVAL_POLICIES, TEST_PLAN, ROI_MEASUREMENT, PILOT_ONBOARDING.

## 2026-12-03: Phase 9 complete (dashboard and reporting)

- No migration. New permission `reports:read` (not for site supervisors).
- Overview: AP counts, open exceptions by severity, purchasing and overdue deliveries, AP aging, project
  spend vs budget, automation and AI use (last 30 days), recent activity, and a demo-data label.
- Reports: AP aging (as-of date, include/exclude exported), project spend by cost code (budget,
  committed, approved and pending invoiced, exposure), PO fulfillment (overdue first), processing and AI
  performance (cycle times, exception and no-exception rates, approval aging, weekly throughput,
  extraction tiers, tokens), and vendor performance (on time, damaged or rejected, invoice variance)
  with minimum-sample rules.
- CSV download for every report (formula-safe, audited). The CSV helper moved to `app/core/csvutil.py`
  and is shared with accounting.
- Purchase orders list: search by PO number.
- Fixed during the phase: two e2e tests were order- and data-sensitive on the shared dev database (a
  search typed before the create finished; the seeded PO pushed off page 1 by POs from earlier runs).
- Deferred: natural-language reporting questions (D-60).

## 2026-12-03: Phase 8 complete (accounting export)

- Migration `0009`: `integration_connections`, `integration_sync_events` and
  `mock_accounting_bills`.
- `AccountingProvider` interface with create, find-by-key (reconciliation) and health. Mock push
  provider (development stand-in) and a CSV + manual-confirmation mode. QuickBooks is deferred.
- Flow: approved → prepare (mapping validation) → `ready_for_export` → export job (outbox) →
  `exported` only once the provider returns a reference. Retries reuse the idempotency key and
  reconcile first, so a timeout never creates a second bill (scenario 9).
- Mappings for vendors and cost codes (finance only, audited); export preview with the exact bill
  payload; export history; CSV download with formula-injection protection.
- New permissions: `accounting:read`, `accounting:export`, `accounting:mappings_manage`.
- Seed: mappings (cost code 31-000 left unmapped on purpose); INV-ABC-1051 approved by the PM and
  exported to the mock; INV-PSF-0907 approved and ready for export.
- Frontend: Accounting page (connection, history, mappings) and an export card on the invoice page.
- Invoice detail now includes `external_accounting_id`.

## 2026-12-03: Phase 7 complete (requisitions, RFQs, quotations)

- Migration `0008`: `requisitions`, `requisition_line_items`, `rfqs`, `rfq_recipients`, `quotations`
  and `quotation_line_items`. The approval CHECK constraints are widened to allow `requisition`.
- Requisition lifecycle (§5.3) with a rule-based completeness check, an information-request loop and
  approval via the Phase 6 engine.
- RFQs to approved vendors only, sent by queued email (generic `communication.send` job).
- Quotations entered manually or from extracted quotation documents. Deterministic line mapping;
  ambiguous lines need confirmation.
- Deterministic quote comparison and recommendation with reasons; audited human selection;
  conversion to a draft PO with source links.
- Seed: 5 requisitions (sourcing with 3 quotes, pending, needs information, draft, rejected).
- Frontend: requisition list, phone-first request form, requisition workspace (approval, RFQ draft
  and send with preview, quote entry or from document, comparison, select, convert).
- Fixed during the phase: the migration helper double-prefixed constraint names unless wrapped in
  `op.f()` (caught when the upgrade failed and rolled back); a quote-entry dead end for multi-item
  requests became a working "add from document" control.

## 2026-12-03: Phase 6 complete (approval workflows and notifications)

- Migration `0007`: `approval_policies` (versioned), `approval_requests`, `approval_steps`,
  `notifications` and `communications`.
- Approval engine: policy selection, sequential and parallel steps, separation of duties, delegation,
  cancellation on change, and audit for every decision. The default policies reproduce CLAUDE.md §5.6
  for POs and invoices, plus a separate non-PO invoice route.
- POs and invoices use the engine. A final approval sets them `approved`; a rejection returns the PO
  to draft (or restores its previous revision) or rejects the invoice.
- Notifications: in-app bell and email via the outbox job and mock provider. Reminder and escalation
  sweep in the worker; `make remind`.
- Policy admin API and UI (edit = new version; owners and finance are notified of changes).
- Backfill converts Phase 4 PO approvals and opens requests for pending items (`make seed` runs it).
- Fixed during the phase:
  - Delegating to a PM not assigned to the project left the approval unreachable; it is now refused.
  - The document upload endpoint was `async` but did blocking database and file work, stalling other
    requests; it is now a sync (threadpool) endpoint.
  - The documents list could show stale data right after an upload; the new row is now inserted
    immediately and the success message links to it. This was the root cause of an intermittent
    browser-test failure.
  - Browser tests now wait until the worker reports that it has started.

## 2026-12-03: Phase 5 complete (invoices, matching, exceptions)

- Migration `0006`: `invoices`, `invoice_line_items`, `invoice_matches` (append-only) and `exceptions`.
- Pure matching engine (`app/modules/matching/engine.py`): line-level three-way matching (accepted
  quantity, cumulative billing, price tolerance), total and line arithmetic, vendor, currency and PO
  validity checks, duplicates, missing or unknown PO and vendor. Every input is stored as evidence.
- Invoice intake from a reviewed document or manually; exact vendor and PO resolution; corrections
  re-run matching; rejection keeps history.
- Exception queue: fingerprinted and deduplicated, SLA due dates, assign or waiting, and resolutions
  with financial-authority checks.
- Seed: 3 more supporting POs and 8 invoices covering clean, partial, quantity, price, duplicate,
  missing-PO and unknown-vendor cases.
- Frontend: invoices list; invoice workspace (match-evidence table, PO-line mapping, fix
  vendor/PO, exceptions with role-aware resolution); exception queue with filters; "Create
  invoice" on reviewed documents.
- Process fix: several scripted text replacements had silently missed reformatted code (purchasing
  seed, a seed assertion, a permission line). Affected development demo invoices were repaired through
  the audited correction service; nothing was deleted. Scripted edits now assert their target exists.

## 2026-12-03: Phase 4 complete (purchase orders and receiving)

- Migration `0005`: `purchase_orders`, `purchase_order_lines`, `purchase_order_versions` and
  `purchase_order_approvals` (append-only), `delivery_records`, `delivery_lines` (append-only),
  `organization_sequences` (PO-2026-0001 numbering) and `idempotency_keys`.
- PO lifecycle API: create, draft edit, submit, approve or reject (demo tier policy with separation of
  duties), send, acknowledge, change order (revise), cancel and close. A DB CHECK keeps the total equal
  to subtotal + tax + shipping.
- Receiving API: record deliveries (partial; accepted, damaged and rejected; units enforced), over-receipt
  override with reason, reverse and dispute. PO status is derived from deliveries.
- `Idempotency-Key` support on PO and delivery creation.
- Seed: the demo story PO (100 beams, deliveries of 40 + 35), a fully received concrete PO and a
  lumber PO awaiting approval, all created through the real services.
- Frontend: PO list, create and edit editor with exact BigInt total previews, detail with approvals,
  revisions and deliveries; phone-friendly receiving; delivery detail with reverse and dispute.
- Fixed during the phase:
  - Decimals were stored as floats in audit and snapshot JSON (D-35).
  - Money fields serialized to strings even in Python-mode dumps.
  - Approval decisions were not flushed, so a second approval in the same transaction could not see
    the first.
  - The totals CHECK could fire before totals were recomputed.
  - A failed request could leave pending changes in a shared session. `get_db` now rolls back.
  - **The cross-tenant route-coverage test had been vacuous.** FastAPI nests included routers, so
    route discovery found nothing. It now reads the OpenAPI schema and fails if it discovers no routes.
  - A flaky browser test relied on leftover development data.

## 2026-12-03: AI cost controls (D-29)

- Tiered extraction: rules first, OpenAI only when needed, with a per-organization daily cap. Image
  AI extraction is opt-in. SDK retries are disabled. Tests and browser tests are forced to the mock.
- Fixed a flaky browser test: it asserted on the list page before navigation finished, and leftover
  development data made the badge text ambiguous.

## 2026-12-03: Phase 3 complete (documents and AI extraction)

- New dependencies (approved): `python-multipart`, `openai`, `pypdf`.
- Migration `0004`: `documents`, `document_extractions` (revision history), `jobs`.
- Upload: type sniffed from the file's bytes; PDFs that are corrupt, encrypted or contain scripts,
  attachments or launch actions are rejected; size limit; per-user rate limit; SHA-256 duplicate
  detection; write-once private storage; authenticated download proxy.
- Extraction pipeline: PDF text layer, then the LLM provider (mock by default, or OpenAI with
  strict JSON schema), then versioned Pydantic schema, then deterministic arithmetic checks,
  per-field confidence thresholds and prompt-injection detection, then `extracted` or `needs_review`.
  No database transaction is held open during the AI call.
- Worker (`make worker`): retries temporary failures with backoff; permanent failures keep the document
  with a safe error and a retry button.
- Human review: accept with corrections or reject. Each review is a new extraction revision, and
  changed fields are audited.
- Frontend: Documents list and upload; review workspace with the original preview, confidence
  indicators, reasons and editable line items.
- Live OpenAI verification (fictional invoices only): see D-27.
- Fixed during the phase: a draft injection pattern ("you are a …") would have flagged ordinary
  invoice text such as "you are a valued customer"; it was replaced with narrower patterns, and a
  test covers benign phrases.

## 2026-12-03: Phase 2 complete (master data)

- Migration `0003`: `projects`, `project_assignments`, `cost_codes`, `project_budgets` (insert-only via trigger),
  `vendors`, `materials`. Composite `(organization_id, id)` foreign keys block cross-tenant links at the
  database level. Codes are unique per organization and case-insensitive.
- APIs for projects, vendors, materials and cost codes: create/list/get/update with search, filters,
  allowlisted sort and pagination. Updates require `version` (409 on a stale version). Unknown fields
  are rejected (422).
- Project assignments. Project managers and site supervisors only see projects they are assigned to or
  manage. Inaccessible projects return 404.
- Budget revisions append a new version (reason required after v1), with current-budget and history
  endpoints. All monetary values are Decimal.
- `GET /reports/dashboard`: live, scoped counts. Metrics the role cannot see are returned as null.
- Seed: 4 projects, 10 vendors, 20 materials, 10 cost codes, 12 budget lines, assignments, and records
  for the second tenant.
- Frontend: Projects (with Budget and Assigned team), Vendors, Materials and Cost codes list, detail and
  edit pages; dashboard cards; conflict-aware edit forms.
- Tests: cross-tenant test that auto-discovers every route with an ID; permission matrix; budget
  immutability; composite-FK enforcement; Playwright master-data flows.

## 2026-12-03: Phase 1 complete (slices 1b–1d)

- **Identity and tenancy:** `organizations`, `users`, `organization_memberships`, `user_sessions`, and an
  append-only `audit_logs` table. A DB trigger rejects UPDATE, DELETE and TRUNCATE (migration `0002`).
- **RBAC:** fixed `Role` and `Permission` enums with an explicit `ROLE_PERMISSIONS` matrix. Admin has no
  financial approval authority.
- **Tenancy core:** `OrgContext`, `TenantRepository` (refuses to run without a context; foreign records
  are reported as not found), and an audit writer that redacts sensitive fields.
- **Money helpers:** Decimal only; floats rejected; ROUND_HALF_UP; Pydantic fields serialize as strings.
- **Auth:** argon2id passwords, server-side sessions (token hash only), HttpOnly SameSite=Lax cookie,
  centrally enforced CSRF, generic login errors, login throttling, organization switching validated
  against membership. All login, logout and switch events are audited.
- **API:** `POST /auth/login|logout|switch-organization`, `GET /users/me`, `GET /organizations/current`,
  `GET /organizations/current/members` (paginated, allowlisted sort).
- **Seed:** `make seed` loads ABC Construction Group (7 role users) plus a second tenant, Summit Builders.
  It is safe to rerun and refuses to run outside development/test.
- **Frontend:** Vite SPA with login, app shell, demo label, permission-aware navigation, organization
  switcher, and a Members page. Vitest unit tests and Playwright smoke tests.
- **Fixed during the phase:**
  - Using `queryClient.clear()` on logout or organization switch detached mounted queries, so the UI
    kept showing the previous user. Replaced with in-place update plus `resetQueries`.
  - Logout UI now updates only after the server confirms.
  - Removed a deprecated SQLAlchemy `Row.tuple()` call. Deprecations raised from `app` now fail the test run.

## 2026-12-03: Phase 1, slice 1a (scaffold)

- Git repository initialized (`main`). Added `.gitignore` and `.env.example` (placeholders only).
- Docker Compose with Postgres 16 on host port 5433 and a separate `construction_ops_test` database.
- Backend (`backend/`, uv): FastAPI app factory; validated settings that fail fast on bad config
  (rejects weak `AUTH_SECRET_KEY` in staging/production and an OpenAI provider without a key/model);
  JSON structured logging; `X-Request-ID` middleware; consistent error envelope that never
  echoes input values or internal error text; `/api/v1/health` and `/api/v1/health/ready`.
- Alembic baseline migration `0001` (citext extension).
- Tooling: ruff, mypy (strict), pytest; Makefile; GitHub Actions CI workflow (inactive until a remote exists).
- Fixed during the slice: unhandled-exception 500 responses were losing the request ID,
  because Starlette's outermost error middleware runs outside the request context.
  These errors are now handled inside the request-context middleware.

## 2026-12-03: Phase 0

- Repository assessment and the Phase 0 docs (product overview, architecture, plan, decisions).
