# Implementation Plan

Phases follow `CLAUDE.md` §13 in order. Each phase is delivered as small slices,
and each slice must pass lint, typecheck, migrations-from-empty, and tests before the next begins.

## Phase status

| Phase | Scope                                                    | Status          |
|-------|----------------------------------------------------------|-----------------|
| 0     | Repository discovery and technical plan                  | Complete (decisions approved 2026-12-03) |
| 1     | Foundation: orgs, auth, RBAC, tenancy, audit, app shell  | Complete 2026-12-03 |
| 2     | Master data: projects, vendors, materials, cost codes, budgets | Complete 2026-12-03 |
| 3     | Documents and AI extraction foundation                   | Complete 2026-12-03 |
| 4     | Purchase orders and receiving                            | Complete 2026-12-03 |
| 5     | Invoice intake, matching, exceptions                     | Complete 2026-12-03 |
| 6     | Approval workflows and notifications                     | Complete 2026-12-03 |
| 7     | Requisitions, RFQs, quotations                           | Complete 2026-12-03 |
| 8     | Accounting integration and export                        | Complete 2026-12-03 |
| 9     | Dashboard and reporting                                  | Complete 2026-12-03 |
| 10    | Hardening and pilot readiness                            | Complete 2026-12-03 (demo-ready; pilot gaps listed) |

## Phase 1 breakdown (next)

| Slice | Content | Tests that gate it |
|-------|---------|--------------------|
| **1a: Scaffold** ✅ | `git init`, `.gitignore`, `.env.example`, `docker-compose.yml` (postgres:16), `backend/` uv project, FastAPI app with `/api/v1/health`, settings via pydantic-settings (fails fast on missing config), structured logging + request-ID middleware, error envelope, Alembic baseline, Makefile, README. | App boots. `alembic upgrade head` succeeds on an empty DB. Health test passes. ruff + mypy are clean. |
| **1b: Tenancy, RBAC, audit core** ✅ | Models + migration: `organizations`, `users`, `organization_memberships`, `audit_logs` (append-only trigger), `idempotency_keys`. `Role`/`Permission` enums + `ROLE_PERMISSIONS` matrix. `OrgContext`, `TenantRepository` base, `require_permission` dependency, audit writer + redactor, `money.py`. | Permission matrix unit tests. Audit UPDATE/DELETE rejected by the DB. Repository refuses to run without a context. Money rounding/currency edge cases. |
| **1c: Authentication** ✅ | `sessions` table, argon2id hashing, login/logout/me, CSRF, login rate limit, org switching validated against membership, `GET /organizations/current`, `GET /organizations/current/members`. Audit login/logout. | Login happy/sad paths. Session revocation. CSRF required on mutating requests. **Cross-tenant suite:** a user in org A gets a 404 for every org-B resource. |
| **1d: Seed + app shell** ✅ | Idempotent seed: ABC Construction Group + a second fictional org (for isolation demos) + 6 role users (demo passwords printed locally, never committed as real secrets). Vite SPA: login, org context header, nav showing only implemented areas, empty dashboard labelled "demo data". | Seed run twice creates no duplicates. Frontend typecheck/build passes. One Playwright smoke test (login → shell). |

Phase 1 acceptance (`CLAUDE.md` §13), verified 2026-12-03:

| Criterion | Evidence |
|-----------|----------|
| User can sign in | `test_auth.py`; Playwright `smoke.spec.ts` |
| User can belong to an organization (and several) | `test_multi_org_user_switches_and_gets_role_of_that_org` |
| Role permissions enforced on backend | `require(Permission)` dependency; `test_site_supervisor_cannot_list_members`; permission-matrix unit tests |
| Cross-tenant tests pass | `test_members_list_is_scoped_to_active_org`, `test_cannot_switch_into_foreign_org` |
| Migrations run from a clean database | `test_migrations_upgrade_downgrade_roundtrip`; `alembic check` reports no drift |
| Frontend displays organization context | `AppShell.test.tsx`; Playwright owner flow |
| No secrets committed | `.env` git-ignored; settings use `SecretStr`; the demo password is a dev-only fictional default, and the seed refuses to run outside development/test |

Deferred from 1b: the `idempotency_keys` table and helper move to **Phase 4**. Master-data creates are naturally safe to retry because a duplicate code returns 409. PO creation is the first create where a duplicate would commit money.

## Phase 2 breakdown

| Slice | Content |
|-------|---------|
| 2a: Schema | `projects`, `project_assignments`, `cost_codes`, `project_budgets` (insert-only, trigger-enforced), `vendors`, `materials`. Composite tenant FKs (D-10). Case-insensitive unique codes per organization. |
| 2b: API | Create/list/get/update with filters, search, pagination and allowlisted sort. Updates require `version` (optimistic concurrency, 409 on mismatch). Project assignments. Budget revisions and history. `GET /reports/dashboard` counts. Every change audited. |
| 2c: Access | Project-scoped roles (PM, site supervisor) see only assigned or managed projects. Route-discovery cross-tenant test. |
| 2d: Seed and UI | Seed 4 projects, 10 vendors, 20 materials, 10 cost codes, budgets and assignments. Pages for projects, vendors, materials, cost codes, and dashboard counts. |

Phase 2 acceptance (`CLAUDE.md` §13), verified 2026-12-03:

| Criterion | Evidence |
|-----------|----------|
| Master data managed according to permissions | `test_manage_permissions` matrix; Playwright procurement vendor flow |
| Duplicate project/vendor codes prevented per organization | `test_duplicate_vendor_code_conflicts_case_insensitively`, `test_same_code_allowed_in_another_org` |
| Budget changes versioned and audited | `test_budget_revisions_are_versioned_and_audited`, `test_budget_history_cannot_be_overwritten` (DB trigger) |
| Project access restrictions work | `test_project_scoped_roles_only_see_assigned_projects`; Playwright PM and site-supervisor flows |
| Dashboard shows seeded counts | `test_dashboard_counts_match_database`; Playwright dashboard test |
| Cross-tenant isolation on every ID route | `test_cross_tenant_routes.py` (auto-discovers routes). A mutation check removing the tenant filter made 13 of 16 tests fail. |

Phase 3 acceptance (`CLAUDE.md` §13), verified 2026-12-03:

| Criterion | Evidence |
|-----------|----------|
| Upload PDF/JPG/PNG within limits | `test_upload_extract_and_download_original`, `test_oversized_upload_rejected`, `test_unsafe_uploads_rejected` (type sniffed from bytes, active-content PDFs refused) |
| Original file immutable | Write-once storage (`test_local_storage_is_write_once_and_read_only`); byte-identical download; corrections create new extraction rows |
| Extraction validates against schema | Versioned Pydantic schemas; `test_schema_violations_force_review`; strict JSON schema for OpenAI |
| Invalid or uncertain extraction goes to review | Arithmetic, missing or low-confidence critical fields, image without OCR: `test_amount_mismatch_goes_to_review` and others |
| AI failure does not lose the document | `test_permanent_failure_keeps_document_and_allows_retry`, `test_transient_failure_retries_then_succeeds` |
| Tenant isolation for documents and download links | Cross-tenant route test covers all 5 document routes; own-uploads-only visibility test |
| Prompt-injection test passes | Unit, integration, Playwright and **live OpenAI** checks (scenario 10). A mutation check disabling the detector made both scenario-10 tests fail. |
| Mock provider works without credentials | Default `LLM_PROVIDER=mock`; the whole suite runs offline |

Phase 4 acceptance (`CLAUDE.md` §13), verified 2026-12-03:

| Criterion | Evidence |
|-----------|----------|
| PO cannot be sent before approval | State machine unit tests; `test_po_cannot_be_sent_before_approval` |
| PO changes after sending are versioned and controlled | `test_change_after_sending_is_versioned_and_needs_reapproval` (snapshot, revision + 1, re-approval, rejection restores prior content as a new revision); versions and approvals are append-only (DB trigger) |
| Multiple deliveries against one PO work | `test_scenario_2_partial_deliveries`; seeded 40 + 35 demo; Playwright |
| Cumulative quantities are correct | Derived from delivery events, never stored counts; receiving rule unit tests |
| Over-receiving creates an exception or requires authorized override | `test_over_receipt_requires_authorized_override` (422 → 403 for site → allowed with reason for procurement, audited) |
| Receiving corrections preserve history | `test_full_receipt_and_reversal_preserve_history` (delivery lines append-only) |
| Idempotency for retried creates (deferred from Phase 1) | `test_idempotent_po_creation`, `test_idempotent_delivery` |
| Unauthorized approval rejected server-side (scenario 7) | `test_scenario_7_unauthorized_approval_rejected_and_logged`; denied attempts by eligible roles are audited |

Phase 5 acceptance (`CLAUDE.md` §13), verified 2026-12-03:

| Criterion | Evidence |
|-----------|----------|
| Clean invoice matches correctly (scenario 1) | `test_scenario_1_clean_invoice_from_document` (upload, extraction, invoice, three-way match, `pending_approval`) |
| Partial delivery case works (scenario 2) | Engine unit test plus `test_scenario_2_partial_deliveries_invoice_75` (75 matches, 25 remaining, a further 25 flagged as cumulative overbilling) |
| Quantity mismatch blocks approval (scenario 3) | 25-unit exception blocks; AP cannot accept it (403, audited); recording the last delivery and re-matching clears it |
| Price mismatch blocks or routes per policy (scenario 4) | +5% against a 2% tolerance raises an exception; only finance can accept; a changed price is a new problem |
| Duplicate detection prevents duplicate export (scenario 5) | Normalized vendor and number check; confirming rejects the duplicate, nothing is deleted. Export comes in Phase 8 and only takes approved invoices. |
| Missing PO is not guessed (scenario 6) | Engine and API tests; non-PO routing needs finance authority |
| Matching is reproducible from stored records and policy version | `invoice_matches` is append-only; evidence holds every input; the policy version includes a hash of the settings |
| All monetary calculations use Decimal | Engine, service and storage; `to_json_safe` |
| Corrections are audited and re-run matching | `test_correcting_vendor_rematches_and_is_audited` |

Phase 6 acceptance (`CLAUDE.md` §13), verified 2026-12-03:

| Criterion | Evidence |
|-----------|----------|
| Configured amount thresholds route correctly | `test_demo_thresholds` (both document types, every boundary); non-PO route; project-specific custom policy |
| Unauthorized users cannot approve | Scenario 7 at unit, API and UI level; admin can configure but not decide; refused attempts are audited (`approval.decision_denied`) |
| Self-approval rules work | Creator or submitter of a PO, and anyone who created or corrected an invoice or reviewed its extraction, is excluded. A mutation check removing the rule fails 2 tests. |
| Policy changes do not rewrite existing approval history | `test_policy_versioning_does_not_rewrite_existing_requests` (v1 request keeps 2 steps; new submissions use v2) |
| Rejected approvals stop the workflow | `test_rejection_stops_workflow` (remaining steps skipped; invoice rejected; further decisions return 409) |
| Reminders are idempotent | `test_reminders_are_idempotent_and_escalate` (second sweep the same day sends nothing; escalation after 48 h raises and later clears an `approval_overdue` exception) |
| All decisions are auditable | `approval.requested · approved · rejected · reassigned · cancelled · decision_denied`, each with policy key, version and amount |
| Sequential and parallel steps; delegation with audit | `test_parallel_steps_custom_policy`, `test_reassignment_to_eligible_peer` (role must fit and the delegate must have project access) |

Phase 7 acceptance (`CLAUDE.md` §13), verified 2026-12-03:

| Criterion | Evidence |
|-----------|----------|
| Incomplete requisition requests clarification | Rule-based completeness check (blocking questions plus suggestions) on submit; procurement's "request information" loop with notification and resubmission |
| RFQ drafted and sent only to authorized, approved vendors | Inactive, unapproved or no-email vendors are refused (422). Emails are queued through the outbox and sent by the worker via the mock provider. |
| Quotation data traceable to source documents | `quotations.source_document_id`, extraction snapshot, audit `quotation.received`; one quotation per document |
| Quote comparison shows delivery, price, terms and exceptions | Deterministic `sourcing/compare.py`: cost for the quantity needed, on-time check, expiry, units, coverage |
| AI recommendation does not place an order | The recommendation is advice only; a person selects (a reason is needed to deviate, audited). Conversion creates a **draft** PO that still needs PO approval. |
| PO created from the selected quote without losing source links | `purchase_orders.requisition_id` and `selected_quotation_id`; each PO line links `requisition_line_item_id` |

Phase 8 acceptance (`CLAUDE.md` §13), verified 2026-12-03:

| Criterion | Evidence |
|-----------|----------|
| Only approved invoices can be exported | `test_only_approved_invoices_can_be_prepared_or_exported` (pending approval → 409 for prepare and export); export before prepare → 409 |
| Mapping validation runs before export | Preview lists every gap; prepare returns 422 with the issues; export re-validates (`test_mapping_removed_after_prepare_blocks_export`) |
| Duplicate export is prevented | Double "export" returns the same event and queues one job; an exported invoice returns 409; the seed run twice leaves one bill |
| Timeout/unknown result is reconciled before retry | Scenario 9 (`timeout_after_receive`: 1 create call, 1 find call, 1 bill, `reconciled = true`) and `timeout_before_receive` (exactly one bill). Mutation check: disabling reconciliation fails both tests. |
| External ID is stored | `invoices.external_accounting_id` and `integration_sync_events.external_id`; audit `invoice.exported` |
| Failed exports remain visible and recoverable | `test_permanent_rejection_is_visible_and_retryable` (event failed with a safe error, connection in error, notification, retry reuses the key and succeeds) |
| No actual payment is initiated | The provider interface has no payment operation; the UI states that only a bill is created |

Phase 9 acceptance (`CLAUDE.md` §13), verified 2026-12-03:

| Criterion | Evidence |
|-----------|----------|
| Every metric is sourced from database queries | `reporting/service.py` (SQL plus pure `calc.py`); no stored or estimated figures; the seeded dashboard shows approved AP of $4,450.00 = INV-ABC-1051 + INV-PSF-0907 |
| Filters are tenant-scoped | Every query filters `organization_id`; `test_other_tenant_cannot_read_reports_by_id` (a foreign `project_id` returns empty) |
| Project scope | `test_scope_and_permissions` (PM sees only managed projects; org-wide reports 403; site supervisor has none). Mutation check: removing the project filter fails it. |
| Report totals reconcile with underlying records | `test_project_spend_reconciles_with_pos_and_invoices` (committed = PO totals; approved + pending = invoice totals; latest budget version only); `test_ap_aging_buckets_and_totals_match_invoices`; `test_po_fulfillment_partial_and_overdue` (75 of 100 accepted, 25 remaining) |
| Empty or insufficient data is communicated clearly | `test_vendor_performance_needs_enough_data`, `test_processing_performance_reports_insufficient_data`, unit tests for `Rate`; UI shows "Not enough data (n)" |
| AI answers include references; read-only tools cannot mutate | Natural-language questions deferred (D-60): there is no AI answer path |
| CSV export | Five report CSVs, formula-safe and audited (`test_csv_exports_are_safe_and_audited`) |

Phase 10 acceptance (`CLAUDE.md` §13), verified 2026-12-03:

| Criterion | Evidence |
|-----------|----------|
| All critical tests pass | Backend, frontend unit and browser suites green (counts in CHANGELOG); browser tests on an isolated database, twice in a row |
| No known critical/high security issues unresolved | Review in SECURITY_AND_PRIVACY.md: polymorphic lookup hardened, shared login lockout, security headers, policy-editor count bug and inert `vendor_approved` condition fixed. Remaining gaps are listed with risk and owner-decision (none rated critical for a demo; several must close before a paying pilot) |
| Restore procedure is tested | `make backup` + `make restore-check`: 42 tables row-for-row, append-only triggers present, schema 0010 |
| Demo can be run from documented setup instructions | README, DEMO_GUIDE.md; `python -m app.seed.e2e_reset` gives a pristine demo database |
| Customer pilot data is isolated | Tenant isolation tests over every ID route; per-organization exports and reports; PILOT_ONBOARDING.md |
| Metrics baseline and measurement definitions documented | REPORTING.md (definitions), ROI_MEASUREMENT.md (baseline plan, formulas, case-study template with measured vs projected sections) |
| No fabricated ROI claims | ROI_MEASUREMENT.md uses placeholders only; reports refuse rates on small samples |
| Load/performance | `scripts/load_test.py`: 1,400 requests, 0 errors, all p95 < 500 ms on demo-size data (dashboard 486 ms, the slowest) |
| Accessibility | `e2e/accessibility.spec.ts` over 20 pages plus keyboard-only sign-in |

## Later phases: key notes and risks

- **Phase 2:** Composite tenant FKs begin here. Project-scoped access for PM/site supervisor. Budgets are versioned (insert-only).
- **Phase 3:** Mock providers come first, then the OpenAI adapter. A prompt-injection fixture (scenario 10) is part of the acceptance suite.
- **Phase 4:** Minimal PO approval (D-15). Receiving is event-based, so corrections are reversal records. Cumulative accepted quantities are computed from events.
- **Phase 5:** The matching engine is a pure function `(po_lines, accepted_qty_by_line, prior_billed_by_line, invoice_lines, policy) → MatchResult`, which makes it reproducible and unit-testable. Scenarios 1–6 are the gate.
- **Phase 6:** The policy engine replaces D-15. Policy versions are snapshotted onto `approval_requests`.
- **Phase 8 (as built, D-53):** sync event `pending → sending → confirmed`, or `unknown` (timeout; reconciled by key on the next attempt) or `failed` (permanent; retry from the invoice). An invoice is never marked exported without an external ID (scenario 9).

## Top risks

| Risk | Mitigation |
|------|------------|
| Scope is large (11 phases), and there is pressure to show the full demo story early | Vertical slices. Seed the POs directly until Phase 7 (A-05). |
| OCR for scanned PDFs and photos is not implemented (D-26) | Images go to manual review with the mock. With OpenAI, images use the vision input. A dedicated OCR adapter plugs in behind `OCRProvider`. |
| PO PDF and email dispatch not implemented | 'Mark as sent' records dispatch. Email sending comes with the Phase 7 email adapter, and PDF rendering is optional (§13 Phase 4 'if feasible'). |
| Login throttle is per-process (D-19) | Move to a shared store before running more than one API worker. |
| Tenant-isolation regressions as endpoints multiply | Parametrized cross-tenant test that auto-discovers routes, plus composite FKs and RLS later. |
| AI extraction quality unknown without real invoices | Mock provider plus a fixture set of fictional invoices. Thresholds are configurable and evaluated on a labelled sample before any pilot. |
| Decimal/rounding inconsistencies between layers | Single `money.py`. Strings over the wire. A property-based test (Hypothesis) for reconciliation. |
| Postgres version mismatch locally (14 vs 16) | Compose-only DB for dev/tests (D-03). |
| No version control yet | `git init` is the first action of slice 1a (pending approval). |
| Approval-role ambiguity in the demo policy table | D-14 mapping, confirmed with the user. |
