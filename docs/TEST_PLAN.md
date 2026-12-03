# Test Plan

What is tested, how to run it, which tests cover each `CLAUDE.md` §11.3 scenario, and what is not
covered. Counts were taken with `cd backend && uv run pytest --collect-only -q` and by counting
tests in `frontend/e2e/*.spec.ts`; they change as tests are added. This document does not claim a
passing run: run the commands below to get current results.

## 1. Test layers

| Layer | Location | Count (as collected) | Needs database | Needs browser |
|-------|----------|----------------------|----------------|---------------|
| Backend unit | `backend/tests/unit/` (14 files) | 176 | No (`-m "not db"`) | No |
| Backend integration | `backend/tests/integration/` (19 files; marked `db`) | 256 | Yes (Postgres 16 test database) | No |
| Frontend unit | `frontend/src/**/*.test.ts(x)` (8 files, Vitest and Testing Library) | not counted here | No | No (jsdom) |
| Browser end-to-end | `frontend/e2e/*.spec.ts` (11 spec files, Playwright, Chromium) | 38 `test(` declarations | Yes (its own `construction_ops_e2e` database, recreated each run) | Yes |
| Static checks | ruff (lint and format), mypy (strict, `app/` only), `tsc`, ESLint | n/a | No | No |

Backend total: 432 tests (176 + 256), from `uv run pytest --collect-only -q`. Unit tests cover pure logic: money, state machines, the
matching engine, approval rules, extraction validation, permissions, reporting math, security
primitives and configuration. Integration tests exercise the real FastAPI app against Postgres,
including migrations, tenancy, audit triggers, the job queue, the worker and the mock providers.

## 2. How to run

Prerequisites (README): Docker Desktop, uv, Node 20+, pnpm 10, make. First time: `make db-up`,
`make install`, `make migrate`, `make seed`.

| Goal | Command | Notes |
|------|---------|-------|
| Unit tests only | `make test-unit` | `pytest -m "not db"`; no Docker needed. |
| All backend tests | `make test` | Needs `make db-up`. Uses `TEST_DATABASE_URL` (default `postgresql+psycopg://postgres:postgres@localhost:5433/construction_ops_test`), never the development database. The schema is migrated to head once per run. |
| One file or test | `cd backend && uv run pytest tests/integration/test_approvals.py::test_rejection_stops_workflow` | |
| Backend lint | `make lint` | `ruff check .` and `ruff format --check .` (includes tests). |
| Backend types | `make typecheck` | `mypy`, strict, `files = ["app"]` (tests are not type-checked). |
| Frontend checks | `make fe-check` | `pnpm typecheck`, `lint`, `test` (Vitest), `build`. |
| Browser tests | `make e2e` | Needs `make db-up`. First runs `python -m app.seed.e2e_reset` (drops, creates, migrates and seeds `construction_ops_e2e`; refuses any database name not ending in `_e2e`), then Playwright starts its own API on port 8010 and web server on port 5180 (`reuseExistingServer: false`) pointed at that database, with `LLM_PROVIDER=mock`, plus a background worker. It never touches the development database. |
| Everything CI runs | `make check` | `lint typecheck test fe-check`. |

Continuous integration (`.github/workflows/ci.yml`, on push to `main` and on pull requests):

- Backend job: Postgres 16 service on port 5433, then `uv sync --frozen`, `ruff check`,
  `ruff format --check`, `mypy`, `pytest` (all 432, with `TEST_DATABASE_URL`).
- Frontend job: `pnpm install --frozen-lockfile`, `typecheck`, `lint`, `test`, `build`.
- E2E job (after backend and frontend): Postgres 16 service, `python -m app.seed.e2e_reset`, Chromium install, `pnpm e2e`, artifacts uploaded on failure.
- No Git remote existed when the workflow was written, so CI (including the e2e job) has not been observed running.

## 3. Test data strategy

| Concern | Approach |
|---------|----------|
| Database isolation | `tests/conftest.py`: the schema is migrated once per session (`alembic upgrade head`). The `db` fixture opens a connection and an outer transaction with `join_transaction_mode="create_savepoint"`; application `commit()` calls only release a savepoint, and the outer transaction is rolled back after each test. Nothing persists, so the append-only audit table never needs deleting. |
| API tests | The `api` fixture overrides `get_db` with the test's session; a failed request rolls back to the last savepoint, as production would. The `client` fixture is the non-transactional variant for tests that need real commits. |
| Worker tests | `worker_scope` reuses the test session so `workers.runner.run_once` can be driven inside a test. Tests drain the queue and make retries due immediately instead of sleeping. |
| Environment | Forced before the app imports settings: `APP_ENV=test`, `LLM_PROVIDER=mock`, `RATE_LIMIT_STORE=memory`, a temporary object-storage directory. Tests never call a paid AI provider. Global throttles and caches are reset around every test. |
| Fixtures and factories | `tests/factories.py` (`make_org`, `make_member`, `make_project`, `make_vendor`, `make_cost_code`), `tests/po_helpers.py` (a `World` of users per role, a project, vendor and cost code, and helpers such as `as_user`, `post`, `sent_po`, `receive`), `tests/pdf_builder.py` (small PDFs with a text layer, optionally with embedded JavaScript, all fictional). |
| Mock and fake providers | `MockLLMProvider` (deterministic extraction from text), flaky and failing providers for retry tests, a fake OpenAI client for adapter tests, `FaultInjectingMockProvider` for accounting (`timeout_after_receive`, `timeout_before_receive`, `reject`). The mock accounting provider is deliberately not idempotent itself, so tests prove that our reconciliation prevents duplicates (D-54). |
| Seeded data for e2e | `make e2e` recreates `construction_ops_e2e` and seeds it with the same seed code as `make seed` (`python -m app.seed.demo`), which creates the fictional ABC Construction Group and a second tenant (Summit Builders), users for each role (password `demo-password-2026`, override `SEED_DEMO_PASSWORD`), master data, requisitions with three quotations, POs with partial deliveries, eight invoices covering each matching scenario, and the complete CLAUDE.md §12.1 story as one linked chain (`app/seed/story.py`: requisition, three quotes, selection, PO approved, sent and acknowledged, deliveries 40 + 35, INV-ABC-2050 from a PDF through mock extraction, a 25-unit exception, supplier contacted, original rejected as superseded, INV-ABC-2050-R for 75 beams matched, approved and exported; `integration/test_seed.py::test_seed_complete_story_is_one_linked_chain`), approvals at different stages and mock exports. It is safe to rerun (`integration/test_seed.py::test_seed_is_idempotent`). The browser tests read this data and create more through the UI. |
| E2E fixtures | `frontend/e2e/fixtures/`: three fictional invoice PDFs (clean, injection, missing invoice number). |
| E2E settings | Chromium only, `fullyParallel: false`, no retries, trace kept on failure. |

## 4. Scenario coverage (CLAUDE.md §11.3)

Backend tests are relative to `backend/tests/`; browser tests to `frontend/e2e/`.

| # | Scenario | Tests |
|---|----------|-------|
| 1 | Clean invoice, upload to export | Covered in segments, not in one flow. Upload, extraction, invoice, three-way match, `pending_approval`, one invoice per document, audit rows `invoice.created`, `invoice.matched`, `approval.requested`: `integration/test_invoices_matching.py::test_scenario_1_clean_invoice_from_document`. Engine: `unit/test_matching_engine.py::test_scenario_1_and_2_partial_delivery_matches`. Approval to export (preview, mapping gate, prepare, export, external ID, single bill, locked after export, audit `invoice.exported`): `integration/test_accounting_export.py::test_clean_invoice_is_exported_once_end_to_end`; approval chain: `integration/test_approvals.py::test_invoice_two_step_approval_with_notifications`. Browser: `invoices.spec.ts::clean invoice passes matching and waits for approval`, `accounting.spec.ts::exported invoice shows the accounting reference and is locked`, `accounting.spec.ts::ready invoice offers export with a mapped bill preview`. |
| 2 | Partial delivery (40 + 35, invoice 75) | `unit/test_matching_engine.py::test_scenario_1_and_2_partial_delivery_matches`; `unit/test_po_and_receiving_rules.py::test_scenario_2_partial_deliveries_accumulate`; `integration/test_purchase_orders_receiving.py::test_scenario_2_partial_deliveries`; `integration/test_invoices_matching.py::test_scenario_2_partial_deliveries_invoice_75` (75 matches, 25 remain, a further 25 flagged as cumulative overbilling); `integration/test_seed.py::test_seed_purchasing_demo_story`; `integration/test_reports.py::test_po_fulfillment_partial_and_overdue`; `purchasing.spec.ts::seeded demo PO shows 75 of 100 beams accepted and 25 remaining`. |
| 3 | Quantity mismatch (accepted 75, billed 100) | `unit/test_matching_engine.py::test_scenario_3_quantity_mismatch_is_25_units`, `::test_cumulative_overbilling_across_invoices`, `::test_missing_delivery_when_nothing_accepted`; `integration/test_invoices_matching.py::test_scenario_3_quantity_mismatch_resolved_by_delivery` (exception blocks, AP cannot accept, a recorded delivery plus re-match clears it); `invoices.spec.ts::demo story invoice: 100 billed, 75 accepted, 25-unit exception; AP cannot accept it`. |
| 4 | Price variance (PO 120, invoice 126, tolerance 2%) | `unit/test_matching_engine.py::test_scenario_4_price_variance_above_2_percent`, `::test_price_within_tolerance_and_favourable_price_pass`, `::test_absolute_price_tolerance`; `integration/test_invoices_matching.py::test_scenario_4_price_variance_accepted_by_controller`, `::test_admin_cannot_accept_financial_variance`; `invoices.spec.ts::controller is offered variance acceptance on the price-variance invoice`. |
| 5 | Duplicate invoice | `unit/test_matching_engine.py::test_scenario_5_duplicate_flagged`, `::test_invoice_number_normalization`; `integration/test_invoices_matching.py::test_scenario_5_duplicate_detected_and_confirmed` (normalized number match, confirmed duplicate is rejected, nothing deleted, original still pending), `::test_corrected_invoice_reusing_number_after_rejection`; `invoices.spec.ts::duplicate and missing-PO invoices are flagged, nothing is guessed`. "No duplicate export" is covered **indirectly**: a rejected duplicate is never approved, and `integration/test_accounting_export.py::test_only_approved_invoices_can_be_prepared_or_exported` proves only approved invoices are exportable. There is no test that exports a confirmed duplicate directly. |
| 6 | Missing PO | `unit/test_matching_engine.py::test_scenario_6_missing_po_is_not_guessed`, `::test_po_number_that_does_not_exist`; `unit/test_extraction.py::test_absent_values_are_null_not_invented`; `integration/test_invoices_matching.py::test_scenario_6_missing_po_not_guessed`; `integration/test_approvals.py::test_non_po_invoice_routes_to_controller`; `invoices.spec.ts::duplicate and missing-PO invoices are flagged, nothing is guessed`. |
| 7 | Unauthorized approval (site supervisor, $12,000) | `unit/test_approval_rules.py::test_scenario_7_and_admin`, `::test_separation_of_duties`; `integration/test_approvals.py::test_scenario_7_site_supervisor_cannot_approve_12000_invoice`, `::test_admin_can_configure_but_not_decide`; `integration/test_purchase_orders_receiving.py::test_scenario_7_unauthorized_approval_rejected_and_logged`, `::test_denied_eligible_approver_attempt_is_audited`; `approvals.spec.ts::controller waits for step 1 and AP cannot decide`. |
| 8 | Cross-tenant access | `integration/test_cross_tenant_routes.py`: `test_every_id_route_is_covered` (fails if a new route taking an ID has no case), `test_foreign_records_are_not_found[<METHOD>-<path>]` (about 64 routes, 404 with no disclosure), `test_random_ids_and_foreign_ids_look_identical`; `integration/test_reports.py::test_other_tenant_cannot_read_reports_by_id`; `integration/test_tenancy_and_audit.py::test_cannot_switch_into_foreign_org`, `::test_members_list_is_scoped_to_active_org`; `master-data.spec.ts::second tenant cannot see the first tenant’s records`. |
| 9 | Export retry after timeout | `integration/test_accounting_export.py::test_scenario_9_timeout_after_receipt_reconciles_instead_of_duplicating` (1 create call, 1 find call, 1 bill, `reconciled = true`), `::test_timeout_before_receipt_creates_exactly_one_bill`, `::test_permanent_rejection_is_visible_and_retryable`; `integration/test_job_queue.py::test_backoff_grows_and_is_capped`, `::test_enqueue_is_idempotent`. |
| 10 | Malicious document instructions | `unit/test_extraction.py::test_injection_text_is_detected_and_forces_review`, `::test_ordinary_invoice_text_is_not_flagged[...]`, `::test_openai_adapter_keeps_document_text_out_of_system_prompt`, `::test_openai_output_with_extra_authority_fields_is_rejected`; `integration/test_documents.py::test_scenario_10_malicious_instructions_change_nothing` (only `document.uploaded` and `document.extracted` are audited; amounts unchanged); `integration/test_ai_cost_controls.py::test_injection_alone_does_not_trigger_ai`; `documents.spec.ts::scenario 10: instructions inside an invoice are flagged and change nothing`. A live OpenAI check on a fictional invoice was run manually on 2026-12-03 (recorded in `AI_GUARDRAILS.md`); it is not automated. |

## 5. Other behavior covered

| Area | Tests |
|------|-------|
| Money and Decimal rules | `unit/test_money.py` (21: floats rejected, half-up rounding, currency mismatch, JSON round trip) |
| Permissions matrix | `unit/test_permissions.py` (23) |
| Authentication, sessions, CSRF, throttling | `integration/test_auth.py` (14), `unit/test_security_primitives.py` |
| Audit append-only and redaction | `integration/test_tenancy_and_audit.py::test_audit_log_is_append_only[...]` (UPDATE, DELETE and TRUNCATE rejected by the database), `::test_audit_redacts_sensitive_values` |
| Migrations | `integration/test_database.py::test_migrations_upgrade_downgrade_roundtrip` |
| Master data and budget history | `integration/test_master_data.py` (33), including versioned budgets and the budget history trigger |
| Reporting | `unit/test_reporting_calc.py`; `integration/test_reports.py` (8: reconciliation with POs and invoices, aging buckets, minimum samples, project scope, CSV safety and audit) |
| Approvals | section 4 rows 1 and 7, plus `integration/test_approvals.py` and `unit/test_approval_rules.py` (all) |
| Requisition and quote comparison | `unit/test_requisition_rules_and_compare.py` (7); `integration/test_requisitions_sourcing.py` (4) |
| Configuration and error handling | `unit/test_config.py`, `unit/test_errors_and_middleware.py`, `unit/test_health.py` |
| Seed data | `integration/test_seed.py` (8) |

## 6. Mutation checks

`docs/IMPLEMENTATION_PLAN.md` records manual mutation checks: a rule was temporarily disabled to see
whether tests fail. They are **not automated** (there is no mutation-testing tool configured), the
results below are as recorded at the time, and they were not re-run for this document.

| Mutation | Recorded result | Tests that guard it |
|----------|-----------------|---------------------|
| Remove the tenant filter | 13 of 16 cross-tenant tests failed (the suite has since grown to 67) | `integration/test_cross_tenant_routes.py` |
| Disable the prompt-injection detector | Both scenario-10 tests failed | `integration/test_documents.py::test_scenario_10_malicious_instructions_change_nothing`, `unit/test_extraction.py::test_injection_text_is_detected_and_forces_review` |
| Remove the self-approval rule | 2 tests failed (the plan does not name them) | Likely guards: `integration/test_approvals.py::test_person_who_corrected_invoice_cannot_approve`, `unit/test_approval_rules.py::test_separation_of_duties` |
| Disable export reconciliation before retry | Both timeout tests failed | `integration/test_accounting_export.py::test_scenario_9_timeout_after_receipt_reconciles_instead_of_duplicating`, `::test_timeout_before_receipt_creates_exactly_one_bill` |
| Remove the project filter from reports | `test_scope_and_permissions` failed | `integration/test_reports.py::test_scope_and_permissions` |

To repeat one: make the temporary edit on a scratch copy, run the named tests, confirm they fail,
then discard the edit. Never leave a mutation in the working tree.

## 7. Hardening checks (Phase 10)

| Check | How | Result recorded |
|-------|-----|-----------------|
| Audit API and timelines | `integration/test_audit_api.py`; `accounting.spec.ts::audit trail: invoice timeline for AP, full log for finance only` | Run the suite for current results. |
| Security headers, HSTS and docs off in production, shared rate-limit store, tenant-checked lookup | `integration/test_hardening.py::test_security_headers_on_every_api_response`, `::test_hsts_and_no_docs_in_production`, `::test_login_lockout_is_shared_between_processes`, `::test_api_login_lockout_with_database_store`, `::test_get_in_org_refuses_other_tenants`. Tests otherwise use `RATE_LIMIT_STORE=memory`. | |
| Permission matrix doc is current | `unit/test_permissions_doc.py::test_permission_doc_matches_code` (fails if `docs/PERMISSIONS.md` is stale), `::test_matrix_invariants` | |
| `vendor_approved` policy condition | `integration/test_approvals.py::test_unapproved_vendor_policy_condition_is_applied` | |
| Accessibility self-check | `accessibility.spec.ts` (2 tests): 20 main pages checked for unlabelled controls, unnamed buttons and links, exactly one `h1`, `html lang`, image `alt`, tabs with `aria-selected` (a planted problem proves the check is not vacuous), plus keyboard-only sign-in. No contrast engine. | |
| Backup and restore | `make backup` (`scripts/backup.sh`: `pg_dump` custom format, documents tarball, `SHA256SUMS`, into gitignored `backups/`); `make restore-check` (`scripts/restore_check.sh`: restores the newest dump into `construction_ops_restore_check`, compares row counts of every table and the trigger count). | Coordinator reports a local run: 42 tables matched, append-only triggers present, schema `0010`. Repeat on the pilot environment. |
| Load test | `scripts/load_test.py` (standard library; run against a server on the e2e database): 200 requests per endpoint, concurrency 10, 2 uvicorn workers; exits 1 on any failed request or a p95 above the budget (500 ms). | Coordinator reports a local laptop run on demo-size data: 1,400 requests, 0 errors, about 211 requests per second; p95 in ms: dashboard 485.5, invoices 68.2, purchase-orders 30.3, exceptions 35.6, approvals 81.7, project-spend 58.6, ap-aging 22.8. Not a production capacity claim. |
| Operations report | `GET /reports/operations` (see `BUSINESS_WORKFLOWS.md`); Reports page Operations tab in `reports.spec.ts` | |

The recorded results in this section are as reported when the checks were run; they were not
re-run for this document.

## 8. Administration and follow-up checks

| Area | Tests |
|------|-------|
| Invitations, role and status rules, owner protection, password reset and change, organization creation, validated and audited control settings | `integration/test_members.py` (8 tests, listed in `BUSINESS_WORKFLOWS.md` section 10) |
| Exception assignees and supplier follow-up | `integration/test_exception_followup.py::test_assign_only_to_people_who_can_work_exceptions`, `::test_supplier_clarification_is_drafted_sent_and_recorded` |
| Delivery ticket or photo as evidence | `integration/test_purchase_orders_receiving.py::test_delivery_ticket_photo_is_attached_as_evidence` |
| Duplicate upload does not reveal another user's document | `integration/test_documents.py::test_duplicate_upload_does_not_reveal_another_users_document` |
| Two-approver step, policy creation and deactivation | `integration/test_approvals.py::test_step_needing_two_distinct_approvers_and_deactivation` |

A clean-environment check was done in place (a copy outside the repository was blocked): a new
Python venv from `uv sync --frozen`, settings only from `.env.example` (`APP_NAME` needed quotes to
be shell-sourceable and was fixed), an empty database migrated to `0011` and seeded twice (125
records created, then 0), API and worker started from the fresh venv with health, sign-in,
dashboard, invoices, exceptions, AP aging and accounting reads working, the audit log refusing the
AP role (403), and a fresh invoice upload extracted by the worker; frontend
`pnpm install --frozen-lockfile` and build succeeded (bundle over 500 kB warning). Not re-tested:
the `make db-up` image pull on a machine without Docker images, and Node and pnpm installation.
This is as reported when it was run, not re-run for this document.

## 9. Known gaps

| Gap | Impact |
|-----|--------|
| No single end-to-end test runs scenario 1 from upload through export, and no browser test does either. The chain is verified in overlapping segments. | A break between segments (for example a status mismatch between matching and approval) would be caught only if one of the segments touches it. |
| Scenario 5 "no duplicate accounting export" is indirect (see section 4). | |
| Browser tests run serially and are not yet observed running in CI (the e2e job exists). Some depend on seeded data. | Failures may reflect seed drift; the database is recreated each run, so stale data is not a cause. |
| CI (backend, frontend and e2e jobs) has not been observed running (no remote at time of writing). | Treat CI results as unverified until a first run. |
| No automated colour-contrast check (it would need a new dependency), no screen-reader testing, and no security scanning or penetration test. The load test is a small local read-path run, not a capacity claim. | `CLAUDE.md` §13 Phase 10 acceptance for those items is not met. |
| No test coverage measurement and no property-based tests (the risk table mentions Hypothesis; it is not installed). | Unknown coverage; rounding is tested with fixed cases only. |
| Extraction accuracy is not measured. The unit and integration tests use fictional fixtures and mock or fake providers. Live OpenAI behavior was smoke-tested once by hand. | Field accuracy and the 0.90 confidence threshold must be evaluated on a labelled sample of customer-approved documents before a pilot. |
| The reminder worker loop (15-minute schedule) is not tested; only `reminders.sweep()` is. | |
| Only the mock accounting, mock email and local storage providers are tested. No S3 or QuickBooks adapter exists. Invitation and reset links are returned to the administrator and shared by hand; no e-mail is delivered. | |
| No MFA or SSO tests (neither exists). No credit note, void or e-mail intake tests (not implemented). | |
| No OCR path is tested for scanned PDFs or photos (no OCR engine exists; they go to manual review). | |
| Frontend unit tests cover shell, login, session, API client, formatting and a few widgets only; feature pages are covered through Playwright. | |
| Row-level security is not implemented; isolation relies on application scoping, composite tenant foreign keys and the cross-tenant route test. | |
| Backup and restore were run only locally; the restore was checked by row and trigger counts, not by running the application against the restored data. | Repeat on the pilot environment. |
