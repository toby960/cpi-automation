# Data Model

Authoritative definitions live in `backend/app/modules/*/models.py` and the migrations in
`backend/alembic/versions/`. This page summarizes the rules.

## Conventions

- UUID primary keys (D-08). `created_at`/`updated_at` are `timestamptz` in UTC.
- Every tenant-owned table has `organization_id`. Child-to-parent references inside a tenant use
  **composite foreign keys** `(organization_id, parent_id) → parent(organization_id, id)` (D-10).
- Business codes (`project_code`, `vendor_code`, `sku_or_code`, cost `code`) are `citext` and unique per
  organization.
- Enumerations are `VARCHAR` + `CHECK` constraint, not native PG enums, so adding values is a simple migration.
- Money: `NUMERIC(18,2)`. Unit prices and quantities: `NUMERIC(18,4)` (D-09). Currency is `CHAR(3)` ISO 4217.
- Editable master data carries an integer `version` for optimistic concurrency.

## Append-only tables (DB triggers reject UPDATE/DELETE)

| Table | Why |
|-------|-----|
| `audit_logs` | Tamper-evident history (also rejects TRUNCATE) |
| `project_budgets` | Budget history must never be overwritten. A revision is a new row with `version + 1`. |
| `purchase_order_versions`, `purchase_order_approvals` | PO change history and approval decisions |
| `delivery_lines` | Receiving events. Corrections are reversals of the parent delivery. |
| `invoice_matches` | Every matching evaluation, so results are reproducible |

## Tables (through Phase 2)

| Table | Key columns / constraints |
|-------|---------------------------|
| organizations | name, status, default_currency, timezone, is_demo |
| users | email (citext, unique), password_hash (argon2id, nullable for future SSO), status |
| organization_memberships | (organization_id, user_id) unique, role, status. The **only** link between users and orgs. |
| user_sessions | token_hash (sha256), csrf_token_hash, active_organization_id, expires_at, revoked_at |
| audit_logs | actor_type/id, action, entity_type/id, before_json/after_json (redacted), reason, request_id |
| projects | (org, project_code) unique; status; project_manager_user_id; dates (end ≥ start) |
| project_assignments | (project_id, user_id) unique; composite FK to projects |
| cost_codes | (org, code) unique; active; external_mapping_json |
| project_budgets | (org, project, cost_code, version) unique; amount ≥ 0; composite FKs to projects and cost_codes |
| vendors | (org, vendor_code) unique; status; approved_vendor. **No bank details or tax IDs in the MVP.** |
| materials | (org, sku_or_code) unique; default_unit; active |
| documents | (org, checksum_sha256) unique; storage_key (write-once object); sniffed content_type; processing_status; last_error_safe |
| document_extractions | (document, extraction_version) unique; provider (mock/openai/human_review); schema_version; extracted_json; confidence/validation/warnings/review_reasons; based_on_extraction_id; source_text (untrusted, never logged) |
| jobs | (org, job_type, idempotency_key) unique; status; attempts/max_attempts; run_after; locked_at/by; last_error_safe |
| purchase_orders | (org, po_number) unique; status; revision / sent_revision; approval_policy_json snapshot; CHECK total = subtotal + tax + shipping; composite FKs to project and vendor |
| purchase_order_lines | (po, line_number) unique, DEFERRABLE; qty > 0; cancelled ≤ ordered; NUMERIC(18,4) qty and price; NUMERIC(18,2) line_total |
| purchase_order_versions | (po, revision) unique; snapshot_json (decimals as strings); change_reason |
| purchase_order_approvals | (po, revision, approver) unique; step_index; decision; policy_version; amount_at_decision |
| delivery_records | (org, delivery_number) unique; status confirmed/disputed/reversed; composite FKs to PO, vendor, project, document |
| delivery_lines | CHECK accepted + damaged + rejected ≤ delivered, all ≥ 0; over_receipt_reason |
| organization_sequences | (org, name) PK; last_value (upsert-locked) |
| idempotency_keys | (org, user, key) unique; endpoint; request_hash; stored response |
| invoices | (org, source_document_id) unique; invoice_number + normalized; vendor/PO/project nullable until resolved; status; non_po_confirmed; duplicate_of_invoice_id; version |
| invoice_line_items | (invoice, line_number) unique, DEFERRABLE; purchase_order_line_id mapping; printed line_total kept as-is |
| invoice_matches | append-only; match_type and status; per-line results; findings with fingerprints; policy version; full evidence_json |
| exceptions | entity (type, id); exception_type; fingerprint; severity; status; blocking; assignment; due_at; amount_at_risk; resolution_code, notes and who/when |
| approval_policies | (org, policy_key, version) unique; document_type; priority; conditions_json; steps_json; due_hours; active |
| approval_requests | entity (type, id, revision); policy id, version and snapshot; amount; project; requested_by; excluded_user_ids (SoD); status; current_step; due_at |
| approval_steps | request; step_number and slot (parallel); approver roles or a specific user; project_scoped; status; decided by/role/comment/at; reassigned_from |
| notifications | (org, user, dedupe_key) unique; kind; title; body; link; read_at |
| integration_connections | (org, kind) unique; provider (mock/csv); status; encrypted_credentials_reference (a pointer, never a secret); last_sync_at; last_error_safe |
| integration_sync_events | (org, idempotency_key) unique; one per exported entity; status pending/sending/unknown/confirmed/failed; attempt_count; job_round; external_id; reconciled; request_payload_json (canonical bill) |
| account_tokens | purpose (invite/password_reset); token_hash unique (SHA-256); user, organization, membership; expires_at; used_at; revoked_at |
| rate_limit_events | key_hash (SHA-256), scope, occurred_at; pruned after a day; not tenant data |
| mock_accounting_bills | development stand-in for an external system; idempotency_key indexed but **not** unique (D-54) |
| communications | channel; recipient; subject; minimal body; provider and message id; status; sent_at |
| purchase_order_approvals | **read-only since Phase 6** (D-46) |
| requisitions | (org, requisition_number) unique; project; requested_by; needed_by; status (§5.3); information_request; selected_quotation_id; purchase_order_id; version |
| requisition_line_items | (requisition, line_number) unique; material; quantity > 0; unit; estimated price; cost code; specifications_json |
| rfqs / rfq_recipients | RFQ number, subject and body (template), status; one recipient per vendor with email, communication id and status |
| quotations | requisition, vendor, optional RFQ; quote no./dates; totals; delivery_days; terms; status; source_document_id (unique) and extraction snapshot |
| quotation_line_items | requisition_line_item_id and how it was mapped; quantity; unit; unit price; line total; lead time |
