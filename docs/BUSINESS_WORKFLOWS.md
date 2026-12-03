# Business Workflows

How each implemented workflow behaves **as built**. Every statement here was checked against the
code (module paths are given per section). Where the code differs from `CLAUDE.md`, the code is
described and the difference is listed under "Differences from the spec" at the end.

Test references use `file::test` and are relative to `backend/tests/` (backend) or
`frontend/e2e/` (browser). Audit actions are the exact strings passed to `record_audit`.

Conventions that apply to every workflow:

- All business queries are scoped by `organization_id`. A record in another tenant returns 404
  (same as a random ID).
- Edits to versioned records need the current `version` in the request; a stale version returns 409.
- Money and quantities are `Decimal`; amounts cross the API as strings.
- AI is used in one place only: document extraction (section 5). Everything else below is
  deterministic code or a human decision.
- Business change and audit row commit in the same transaction.
- The audit trail is readable in the app: `GET /api/v1/audit-logs` (`audit:read`; filters `action`
  prefix, `entity_type`, `entity_id`, `actor_id`, `since`, `until`; newest first; Audit log page),
  and `GET /invoices/{id}/timeline` and `GET /purchase-orders/{id}/timeline` (the record plus its
  exceptions, approval requests and deliveries or source document, oldest first; needs the record's
  read permission; shown as an "Audit timeline" card on the detail pages). Tests:
  `integration/test_audit_api.py::test_invoice_timeline_shows_the_whole_lifecycle`,
  `::test_po_timeline_includes_deliveries_and_scope`; `accounting.spec.ts::audit trail: invoice timeline for AP, full log for finance only`.
- Background work is visible to administrators on `GET /reports/operations` (Reports, Operations
  tab): jobs by type and status, oldest queued job, stuck running jobs, recent failures with safe
  errors, failed documents, unresolved exports, overdue approvals.

Contents: 1 Requisition, 2 Sourcing, 3 Purchase order, 4 Receiving, 5 Document intake and
extraction, 6 Invoice matching, 7 Exception resolution, 8 Approval, 9 Accounting export,
10 Member, organization and settings administration.

---

## 1. Requisition

Code: `modules/requisitions/` (`rules.py`, `service.py`, `router.py`).

| Item | Behavior |
|------|----------|
| Business purpose | Capture a material request from the field, check it is complete, and route it for approval before sourcing. |
| Trigger | A user with `requisitions:create` (project manager, site supervisor, procurement manager, owner, admin) creates a draft and submits it. |
| Required inputs | Project (must be accessible to the user and not completed or archived), needed-by date, delivery location, at least one line with description, quantity > 0 and unit. Cost code, material, specifications, estimated unit price and justification are optional. |
| Validation | `check_completeness` (pure function) returns *blocking* questions (no lines; no needed-by date; needed-by date in the past; no delivery location; blank description, zero quantity or blank unit on a line) and *suggestions* (needed within 3 days; line without material or specifications; line without cost code; estimated value of $5,000 or more without a justification). Submission is refused with 422 `requisition_incomplete` while any blocking question remains. |
| State transitions | `draft -> submitted -> pending_approval` (submit performs both steps in one call and opens the approval request). `pending_approval -> approved` or `rejected` (through the approval engine). `submitted` / `pending_approval -> needs_information -> submitted` (procurement asks for information; requester edits and resubmits). `approved -> sourcing` (automatic on the first RFQ send or quotation) `-> converted` (conversion to a draft PO). `cancelled` from draft, submitted, needs_information, pending_approval, approved, sourcing. `rejected`, `converted`, `cancelled` are terminal. Only `draft` and `needs_information` are editable. |
| AI involvement | None. Completeness questions are rule-based (decision D-49). |
| Deterministic rules | Completeness check above. Approval policy `requisition-default` (see `APPROVAL_POLICIES.md`). The requester and the submitter cannot approve. Estimated total is the sum of quantity x estimated unit price (lines without a price count as 0). |
| Human decisions | Requester submits. Project manager, procurement manager or owner approves or rejects (rejection needs a reason). Procurement (`requisitions:review`) asks for more information or cancels others' requests. |
| Failure and retry | Validation and transition errors return 422 or 409 and change nothing. Requesting information cancels the active approval request, so a resubmission starts a new one. No background jobs. |
| Audit events | `requisition.created`, `requisition.updated`, `requisition.submitted`, `requisition.information_requested`, `requisition.cancelled`, `requisition.sourcing_started`, `requisition.approved`, `requisition.rejected`, plus `approval.requested`, `approval.approved`, `approval.rejected`, `approval.cancelled`. |
| Notifications | `requisition_needs_information` to the requester; `requisition_ready` to all active procurement managers when approved. |
| Tests | `unit/test_requisition_rules_and_compare.py::test_transitions`, `::test_completeness_blocks_and_suggests`; `integration/test_requisitions_sourcing.py::test_full_story_requisition_to_draft_po`, `::test_information_request_loop`, `::test_unapproved_requisition_cannot_be_sourced_and_scoping`; `integration/test_cross_tenant_routes.py::test_foreign_records_are_not_found[POST-/requisitions/{req_id}/submit]` (and the other requisition routes); `requisitions.spec.ts` (both tests). |

---

## 2. Sourcing: RFQ, quotation, comparison, selection, conversion

Code: `modules/sourcing/` (`service.py`, `compare.py`, `models.py`), routes in
`modules/requisitions/router.py`. Requires `sourcing:manage` (procurement manager, owner, admin).

| Item | Behavior |
|------|----------|
| Business purpose | Ask approved vendors for quotes, compare them on the requisition's own quantities, let a person choose, and create a **draft** PO from the choice. |
| Trigger | A requisition in `approved` or `sourcing`. Any other status is refused with 409. |
| Required inputs | RFQ: one or more vendor IDs, optional response due date and message. Quotation: vendor, at least one priced line (entered manually, or created from an extracted quotation document). Selection: a quotation ID, plus a reason if it is not the recommendation. |
| Validation | RFQ vendors must be `active` **and** `approved_vendor`, and have a contact email (422 otherwise). A quotation needs at least one line. One quotation per source document (409 on a second). A quotation document must be of type `quotation`, have a completed or extracted state and a usable (not rejected) extraction; the vendor is resolved by exact normalized name or must be chosen. Quote lines map to requisition lines: confirmed mapping, a single-line-to-single-line pairing, or an exact description or material-name match when unique; otherwise `unmatched`. It never guesses between candidates. |
| State transitions | RFQ: `draft -> sent` (`closed` and `cancelled` exist in the enum but nothing sets them). Quotation: `received -> accepted` (the selected one) or `rejected` (the others). `under_review` and `expired` exist but nothing sets them; expiry is evaluated at comparison time from `valid_until`. Requisition: `approved -> sourcing` on first RFQ send or quotation, `-> converted` on conversion. |
| AI involvement | Only the optional extraction of a quotation document (section 5). Comparison and recommendation are deterministic, not AI. |
| Deterministic rules | `compare.evaluate` prices the **requisition** quantity at each quote's unit price, plus tax and shipping. A quote is *eligible* only if it covers every requisition line (same unit; a short quantity is flagged), has not expired, comes from an active vendor, and is not rejected or expired. Estimated delivery is today plus `delivery_days`; "on time" means on or before the needed-by date. Recommendation: lowest comparable total among eligible, on-time quotes (tie-break: fewer delivery days); if none is on time, lowest among eligible with a note; if none is eligible, no recommendation. |
| Human decisions | A person selects the quote. Selecting anything other than the recommendation needs a reason (422). A person confirms uncertain line mappings (`quotation.line_mapped`). Conversion creates a draft PO only; the PO still needs submission and approval. |
| Failure and retry | RFQ emails go through the email outbox to the mock provider (nothing is sent to a real mailbox). A rejected quote selection, missing mapping, or unpriced requisition line returns 422 and changes nothing. |
| Audit events | `rfq.drafted`, `rfq.sent`, `quotation.received`, `quotation.line_mapped`, `quotation.selected`, `requisition.converted` (all recorded against the requisition), then `purchase_order.created` for the new PO. |
| Source traceability | `quotations.source_document_id` and the extraction snapshot; `purchase_orders.requisition_id`, `selected_quotation_id`; each PO line links to its requisition line. |
| Tests | `unit/test_requisition_rules_and_compare.py::test_story_recommendation_prefers_on_time_over_cheaper_late`, `::test_ineligible_quotes_are_never_recommended`, `::test_no_on_time_quote_and_no_eligible_quote`, `::test_short_quantity_is_flagged`, `::test_line_mapping_never_guesses`; `integration/test_requisitions_sourcing.py::test_full_story_requisition_to_draft_po`, `::test_quotation_from_document_is_traceable`, `::test_unapproved_requisition_cannot_be_sourced_and_scoping`; `integration/test_seed.py::test_seed_requisitions`; `requisitions.spec.ts` (both tests). |

---

## 3. Purchase order, including change orders

Code: `modules/purchase_orders/` (`rules.py`, `service.py`, `router.py`).

| Item | Behavior |
|------|----------|
| Business purpose | Record an authorized commitment to a vendor, control changes after approval, and track fulfillment. |
| Trigger | Manual creation (`purchase_orders:manage`: procurement manager, owner, admin), or conversion from a requisition (section 2). |
| Required inputs | Project, vendor, at least one line (description, quantity, unit, unit price). Cost code on every line is required to **submit**. Tax and shipping are optional. |
| Validation | Project must be accessible and not completed or archived. Vendor must be `active` and `approved_vendor`. Cost codes must exist and be active. Submission needs a positive total and a cost code on every line. Totals are recomputed server-side (`total = subtotal + tax + shipping`, also a database CHECK). PO numbers are per-organization sequence numbers. `Idempotency-Key` on create returns the original result on retry. |
| State transitions (`rules.ALLOWED_TRANSITIONS`) | `draft -> pending_approval` (submit) or `cancelled`. `pending_approval -> approved` (all approval steps done), `draft` (rejected, first revision only), `cancelled`. `approved -> sent`, `pending_approval` (change order), `cancelled`. `sent -> acknowledged`, `partially_received`, `fully_received`, `pending_approval`, `cancelled`, `closed`. `acknowledged`, `partially_received`, `fully_received` also move among each other (receiving and reversals recompute status) and to `closed`. `closed` and `cancelled` are terminal. `sent` can only be reached from `approved`: a PO cannot be sent before approval. "Sending" records dispatch (`sent_at`, `sent_revision`); no email or PDF is generated. Acknowledgement is a separate step with an optional vendor reference. |
| Edits | Only a `draft` PO can be edited in place (`PATCH`). After approval, changes go through `POST /purchase-orders/{id}/revise` (status must be approved, sent, acknowledged, partially received or fully received). |
| Change order | `revise` snapshots the current revision into `purchase_order_versions`, applies the new header and lines, increments `revision`, sets status to `pending_approval`, clears the approver, and opens a new approval request under the policy matching the new total. Lines with accepted quantity cannot drop below it; lines with deliveries cannot be removed; units cannot change once receiving started. **Rejecting** a change order keeps the rejected content as a version and restores the last approved content as a *new* revision (history only grows). Goods can still be received while a change order awaits approval (`can_receive` depends on `sent_revision`). |
| Cancel and close | `cancel` is refused once goods were delivered ("close instead") and cancels any active approval. `close` needs a reason. |
| AI involvement | None. |
| Deterministic rules | State machine; totals; approval routing by amount (`APPROVAL_POLICIES.md`); creator and submitter of each revision cannot approve. |
| Human decisions | Submit, approve or reject (policy-eligible approvers), send, acknowledge, revise, cancel, close. |
| Failure and retry | Invalid transition returns 409 `invalid_state_transition` with `from` and `to`. Approval-engine denial returns 403 and is audited. No background jobs. |
| Audit events | `purchase_order.created`, `.updated`, `.submitted`, `.approved`, `.rejected`, `.sent`, `.acknowledged`, `.revised`, `.cancelled`, `.closed`; approval events as in section 8. `purchase_order_versions` and approvals are append-only (database trigger). |
| Tests | `unit/test_po_and_receiving_rules.py::test_illegal_transitions_rejected[...]`, `::test_cannot_send_before_approval_but_can_after`, `::test_terminal_states_have_no_exits`, `::test_receiving_allowed_only_after_sending`; `integration/test_purchase_orders_receiving.py::test_po_numbering_totals_and_draft_edit`, `::test_po_cannot_be_sent_before_approval`, `::test_two_step_approval_for_12000_dollars`, `::test_rejection_returns_to_draft`, `::test_stale_version_rejected`, `::test_vendor_must_be_active_and_approved`, `::test_idempotent_po_creation`, `::test_change_after_sending_is_versioned_and_needs_reapproval`, `::test_revision_can_change_tax_and_shipping`; `purchasing.spec.ts::create, approve, send and partially receive a purchase order`. |

---

## 4. Receiving, including reversal

Code: `modules/receiving/` (`rules.py`, `service.py`, `router.py`).

| Item | Behavior |
|------|----------|
| Business purpose | Record what actually arrived, in what condition, as individual events, so invoices can be matched against accepted quantities. |
| Trigger | Site supervisor, project manager or procurement manager (`receiving:create`) records a delivery against a PO that has been sent. |
| Required inputs | PO, and for each delivered line: PO line, quantity delivered, accepted, damaged, rejected. Optional: received time, location, carrier reference, notes, delivery-ticket document, over-receipt reason, `Idempotency-Key`. The receiving screen can attach a delivery ticket or photo, which is stored as the delivery's `source_document_id` (evidence only; `integration/test_purchase_orders_receiving.py::test_delivery_ticket_photo_is_attached_as_evidence`). |
| Validation | PO must have been sent and not be draft, closed or cancelled (409). Received time cannot be more than 1 hour in the future. Each quantity is non-negative; delivered must be greater than zero; accepted + damaged + rejected must not exceed delivered. A PO line may appear once per delivery. A unit that differs from the PO line's unit is refused (no unit conversion). Site users must be assigned to the project. |
| Over-receipt | If cumulative accepted quantity would exceed ordered quantity (net of cancelled) plus the tolerance (`organizations.settings_json.receiving.over_receipt_tolerance_pct`, default 0), the request is refused with 422 `over_receipt` unless an over-receipt reason is supplied **and** the caller holds `receiving:override` (procurement manager, finance controller, owner, admin). Others get 403. |
| State transitions | A delivery is created directly as `confirmed`. `confirmed -> disputed` (dispute with a reason) and `confirmed` or `disputed -> reversed` (reversal with a reason, `receiving:reverse`: procurement manager, finance controller, owner, admin). `draft` and `submitted` exist in the enum but nothing creates them. `confirmed` and `disputed` count toward received quantities; `reversed` does not. |
| PO status effect | After each delivery or reversal the PO status is recomputed from the delivery events (never stored counters): any accepted quantity gives `partially_received`, all lines complete gives `fully_received`, none falls back to `sent` or `acknowledged`. Receiving never closes a PO. |
| AI involvement | None (a delivery ticket can be attached as evidence; it does not decide acceptance). |
| Deterministic rules | `validate_outcome`, `check_over_receipt`, `summarize` in `receiving/rules.py`. Remaining quantity = open quantity - accepted (never below 0). |
| Human decisions | What was accepted, damaged or rejected; whether to override an over-receipt; whether to dispute or reverse. |
| Failure and retry | Rule violations return 422 and write nothing. Retried creates with the same `Idempotency-Key` return the first result. Corrections are reversal events; delivery lines are append-only (database trigger). |
| Audit events | `delivery.recorded`, `delivery.over_receipt_override`, `delivery.disputed`, `delivery.reversed`. |
| Tests | `unit/test_po_and_receiving_rules.py::test_invalid_line_outcomes[...]`, `::test_scenario_2_partial_deliveries_accumulate`, `::test_over_receipt_detection_with_tolerance`, `::test_cancelled_quantity_reduces_what_is_open`; `integration/test_purchase_orders_receiving.py::test_scenario_2_partial_deliveries`, `::test_full_receipt_and_reversal_preserve_history`, `::test_over_receipt_requires_authorized_override`, `::test_receiving_quantity_and_unit_rules[...]`, `::test_cannot_receive_against_unsent_po`, `::test_unassigned_site_supervisor_cannot_see_or_receive`, `::test_idempotent_delivery`; `purchasing.spec.ts::seeded demo PO shows 75 of 100 beams accepted and 25 remaining`. |

---

## 5. Document intake and extraction

Code: `modules/documents/`, `ai/extraction/` (`pipeline.py`, `validation.py`), `ai/providers/`,
`workers/`.

| Item | Behavior |
|------|----------|
| Business purpose | Store the original document immutably, propose structured fields, and put anything uncertain in front of a person. |
| Trigger | Upload (`documents:upload`: AP, finance, procurement, project manager, site supervisor, owner, admin). `process=true` (default) queues an extraction job. `POST /documents/{id}/process` queues or re-queues one. |
| Required inputs | File (PDF, PNG or JPEG, up to `DOCUMENT_MAX_UPLOAD_MB`, default 25) and a document type: invoice, purchase_order, quotation, delivery_ticket, receipt, credit_note, other. |
| Validation | The file type is decided from the leading bytes (the declared type and extension are ignored). PDFs containing `/JavaScript`, `/JS`, `/Launch`, `/EmbeddedFile`, `/RichMedia` or `/XFA`, or that cannot be parsed, are refused (422). Empty or oversized files are refused. Uploads are rate-limited (`DOCUMENT_UPLOADS_PER_10_MIN`, default 60 per user). A byte-identical file already in the organization returns the existing document (`duplicate: true`) and is audited. Users without `documents:read` see only their own uploads. If a user without `documents:read` uploads a file that matches another user's existing document, the call returns 409 and does not reveal that document (`integration/test_documents.py::test_duplicate_upload_does_not_reveal_another_users_document`). |
| State transitions (`processing_status`) | `uploaded -> queued -> processing -> extracted` (clean) or `needs_review` (any review reason). Review accept: `-> completed`. Review reject: `-> failed`. Job failure: `queued` again with "Retrying automatically" while attempts remain, else `failed`. Original bytes are never modified; storage is write-once. |
| Extraction tiers | (1) `LLM_PROVIDER=mock`: deterministic, offline (tests, e2e). (2) Otherwise a free rule-based extractor reads the PDF text layer first (it understands only the same labelled plain-text layout as the mock, so real supplier layouts often fall through); if its result has no review reason an AI could fix, no AI call is made. (3) OpenAI (`LLM_PROVIDER=openai`, needs `OPENAI_API_KEY` and `OPENAI_MODEL`) only when the rules result is insufficient, within `AI_DAILY_CALL_LIMIT_PER_ORG` (default 25 per organization per UTC day); beyond the cap the rule-based result goes to manual review. Images call OpenAI only when `OPENAI_IMAGE_EXTRACTION=true`; otherwise they go to manual review. Scanned PDFs with no text layer go to manual review (no OCR engine). |
| AI involvement | OpenAI receives only the document text (or image) with a system prompt that labels the document as untrusted data, and returns JSON under a strict, closed schema (`invoice.v1` and the schemas for quotation, purchase order and delivery ticket). It never sees tenant or record IDs and cannot change statuses or amounts. |
| Deterministic rules | Output is validated by Pydantic (unknown fields rejected, floats rejected for money). Arithmetic: line total = quantity x unit price, subtotal = sum of lines, total = subtotal + tax + shipping - discount, due date not before invoice date (tolerance `0.01`, per-organization override). Critical fields (invoice: vendor_name, invoice_number, currency, total_amount, invoice_date; quotation: vendor_name, quote_number, currency, total_amount) must be present with confidence at least 0.90 (override `settings_json.extraction.critical_threshold`). Missing line items, a schema failure, a document-type mismatch, or an unknown type send the document to review. A deterministic detector flags instruction-like text (for example "ignore previous instructions", "approve this invoice") and forces review regardless of what the model says. |
| Human decisions | A reviewer (`documents:review`: AP, finance, owner, admin) accepts (optionally with corrected data) or rejects. Accepting totals that do not reconcile needs a reason. The review creates a new `human_review` extraction revision; the machine row is only marked `superseded`. |
| Failure and retry | Jobs are claimed with `FOR UPDATE SKIP LOCKED`. Transient provider errors (timeout, rate limit, 5xx) retry with exponential backoff and jitter (base 15 s, cap 15 min) up to `AI_EXTRACTION_MAX_RETRIES` (default 3) retries. Permanent errors (bad credentials, refusal, malformed output) fail immediately and allow a manual retry. A crashed job is retried after a 15-minute stale lock. The database transaction is closed while the provider is called. The document is never lost. |
| Audit events | `document.uploaded`, `document.duplicate_upload_detected`, `document.processing_requested`, `document.extracted` (system actor), `document.extraction_failed` (system actor), `document.extraction_reviewed`, `document.extraction_rejected`. |
| Data handling | `source_text` is stored on the extraction for review and is not logged. Token usage is stored per AI extraction. |
| Tests | `unit/test_extraction.py` (schema, arithmetic, confidence, injection detector, OpenAI adapter with fake client, file sniffing, active PDFs, write-once storage); `integration/test_documents.py::test_upload_extract_and_download_original`, `::test_duplicate_file_returns_existing_document`, `::test_unsafe_uploads_rejected[...]`, `::test_oversized_upload_rejected`, `::test_amount_mismatch_goes_to_review`, `::test_image_without_ocr_goes_to_review`, `::test_scenario_10_malicious_instructions_change_nothing`, `::test_transient_failure_retries_then_succeeds`, `::test_permanent_failure_keeps_document_and_allows_retry`, `::test_review_accept_with_correction_creates_new_revision`, `::test_review_rules`, `::test_upload_rate_limit`; `integration/test_ai_cost_controls.py` (all 5); `integration/test_job_queue.py` (all 3); `documents.spec.ts` (all 4). |

---

## 6. Invoice intake and matching

Code: `modules/invoices/service.py`, `modules/matching/engine.py` (pure function),
`modules/exceptions/service.py`.

| Item | Behavior |
|------|----------|
| Business purpose | Turn an extracted invoice into a record, compare it with the PO and accepted deliveries at line level, and block approval when something does not reconcile. |
| Trigger | `POST /invoices/from-document` (a document that is `extracted` or `completed`), or `POST /invoices` (manual entry); both need `invoices:manage` (AP, owner, admin). Re-matching runs after every correction, exception resolution, or `POST /invoices/{id}/match`. |
| Required inputs | Invoice number, currency, totals, at least one line. From a document: the extraction must have an invoice number (correct it in review first) and must not be rejected or superseded. One invoice per source document (409). |
| Resolution (no guessing) | Vendor: exact normalized name (ignoring LLC, Inc, Corp and similar) against **active** vendors, and only if exactly one matches. PO: exact PO number (case-insensitive). Invoice lines map to PO lines explicitly, or automatically only for a single-line pair, a unique material, or a unique description; otherwise `unmatched_line`. |
| State transitions | Created in `matching`. A match with open blocking exceptions sets `exception` (and cancels any active approval). A match with none sets `pending_approval` and opens the approval request automatically (there is no separate "submit for approval" call). Approval completion sets `approved` (section 8); `reject` sets `rejected`. Export statuses are in section 9. Corrections, re-matching and rejection are allowed in `received`, `needs_review`, `matching`, `exception`, `pending_approval`; an approved or exported invoice cannot be edited or re-matched (409). |
| AI involvement | None after extraction. Matching, duplicate decisions and routing are deterministic. |
| Deterministic rules (`engine.evaluate`) | Document level: duplicate (same vendor and same normalized number on another invoice that is not rejected or void; needs a resolved vendor; amount is recorded as evidence but is not part of the test); unknown vendor; total reconciliation (lines + tax + shipping - discount against the stated total, tolerance 0.01); line arithmetic. With a PO: vendor mismatch; currency mismatch (no conversion); PO draft, cancelled or never sent (`po_invalid`); unit mismatch (`uom_mismatch`); unit price above PO price (`price_variance`: flagged only when the increase exceeds **both** `price_tolerance_pct`, default 2, and `price_tolerance_amount`, default 0; prices below the PO are not flagged); cumulative billed quantity (this invoice plus earlier non-rejected invoices on the same PO line, ordered by receipt time) above `min(accepted, ordered - cancelled)` plus `quantity_tolerance_pct` (default 0) gives `quantity_variance`, or `missing_delivery` when nothing is accepted. Without a PO: `missing_po` or `po_not_found` unless a finance user confirmed it as non-PO. |
| Reproducibility | Each evaluation appends an `invoice_matches` row (append-only by trigger) with the full evidence, per-line results, findings and `tolerance_policy_version` (`matching.v1:<hash of the settings>`). `match_type` is `three_way` or `non_po`; `two_way` exists in the enum but is not produced. |
| Human decisions | Correct extracted data (cancels any approval and re-matches); resolve or accept exceptions (section 7); reject an invoice with a reason; confirm non-PO routing (finance authority). |
| Failure and retry | Matching is idempotent: re-running with unchanged data keeps the same open exceptions (same fingerprint) and appends a new match row. Approvals are never carried across changed data. |
| Audit events | `invoice.created`, `invoice.matched`, `invoice.corrected`, `invoice.rejected`, `invoice.non_po_confirmed`, `invoice.approved`; exception events in section 7. |
| Tests | `unit/test_matching_engine.py` (all 16); `integration/test_invoices_matching.py::test_scenario_1_clean_invoice_from_document`, `::test_scenario_2_partial_deliveries_invoice_75`, `::test_scenario_3_quantity_mismatch_resolved_by_delivery`, `::test_scenario_4_price_variance_accepted_by_controller`, `::test_scenario_5_duplicate_detected_and_confirmed`, `::test_corrected_invoice_reusing_number_after_rejection`, `::test_scenario_6_missing_po_not_guessed`, `::test_correcting_vendor_rematches_and_is_audited`, `::test_invoice_visibility_by_role`, `::test_match_history_is_append_only`; `integration/test_seed.py::test_seed_invoices_cover_every_scenario`; `invoices.spec.ts` (all 5). |

---

## 7. Exception resolution

Code: `modules/exceptions/service.py`, `modules/exceptions/router.py`.

| Item | Behavior |
|------|----------|
| Business purpose | Make every discrepancy visible, assigned and resolved by someone with the right authority, without hiding the evidence. |
| Trigger | Findings from matching (and the overdue-approval sweep) are synced into the exception queue. |
| Exception types | `duplicate_invoice`, `unknown_vendor`, `total_mismatch`, `line_arithmetic`, `po_not_found`, `missing_po`, `vendor_mismatch`, `currency_mismatch`, `po_invalid`, `unmatched_line`, `uom_mismatch`, `price_variance`, `missing_delivery`, `quantity_variance`, `approval_overdue` (non-blocking, entity is the approval request). |
| Severity and due date | `critical`, `high`, `medium`, `low`, `info`. `due_at` = creation + 1, 2, 3, 5, 10 days respectively (calendar days). |
| State transitions | `open -> assigned` (assign only to an active member whose role holds `exceptions:resolve`; `GET /exceptions/assignees` lists them) `-> waiting_external` (note) `-> resolved`. Rejecting an invoice sets its open exceptions to `dismissed` (`invoice_rejected`). A re-match that no longer finds the problem resolves it as `cleared_by_rematch` (system). |
| Deduplication | Each finding has a fingerprint (type, key, hash of its evidence numbers). Same fingerprint and still open: kept. Same fingerprint already accepted: no longer blocking. Changed numbers: a new exception (an earlier acceptance does not carry over). |
| Resolution codes and authority | Financial (need `exceptions:accept_financial`: finance controller, owner; **not** admin or AP): `variance_accepted` (for `price_variance`, `quantity_variance`, `missing_delivery`, `total_mismatch`, `line_arithmetic`, `uom_mismatch`), `not_a_duplicate` (`duplicate_invoice`), `non_po_confirmed` (`missing_po`, `po_not_found`; sets the invoice non-PO and routes it to the non-PO approval policy). Operational (`exceptions:resolve`: AP, finance, procurement, owner, admin): `duplicate_confirmed` (rejects the invoice, records `duplicate_of_invoice_id`), `resolved_externally` (any type, for example a corrected invoice or a newly recorded delivery; the invoice is re-matched and the finding reappears if the cause remains). `unknown_vendor`, `vendor_mismatch`, `currency_mismatch`, `po_invalid`, `unmatched_line` can only be cleared by fixing the data and re-matching, or `resolved_externally`. |
| AI involvement | None. The recommended action text is a fixed template per finding, and the supplier message (`GET /exceptions/{id}/supplier-message`) is a template draft, not AI. |
| Human decisions | Assignment, resolution and acceptance, always attributed to a user. Contacting the supplier (`POST /exceptions/{id}/contact-supplier`, `exceptions:resolve`) queues the message through the outbox to the mock e-mail provider (nothing is delivered to a real mailbox), sets the exception to `waiting_external`, and records it (`GET /exceptions/{id}/communications`). An identical message to the same recipient within 10 minutes is not queued twice. |
| Failure and retry | An unauthorized acceptance returns 403 and is audited (`exception.resolution_denied`, committed even though the request fails). Resolving a closed exception returns 409. After resolution the invoice is re-matched; a clean result moves it to `pending_approval`. |
| Audit events | `exception.created` (system), `exception.assigned`, `exception.waiting_external`, `exception.supplier_contacted`, `exception.resolved`, `exception.resolution_denied`, `exception.cleared` (system). |
| Tests | `unit/test_matching_engine.py::test_fingerprint_stable_for_same_numbers_and_changes_otherwise`; `integration/test_exception_followup.py::test_assign_only_to_people_who_can_work_exceptions`, `::test_supplier_clarification_is_drafted_sent_and_recorded`; `integration/test_invoices_matching.py::test_scenario_3_quantity_mismatch_resolved_by_delivery`, `::test_scenario_4_price_variance_accepted_by_controller`, `::test_admin_cannot_accept_financial_variance`, `::test_scenario_5_duplicate_detected_and_confirmed`, `::test_scenario_6_missing_po_not_guessed`; `integration/test_approvals.py::test_reminders_are_idempotent_and_escalate` (overdue exception); `invoices.spec.ts::exception queue filters by type`, `::demo story invoice: 100 billed, 75 accepted, 25-unit exception; AP cannot accept it`. |

---

## 8. Approval

Code: `modules/approvals/` (`rules.py`, `service.py`, `router.py`, `reminders.py`). Default policies
and admin procedures are in `APPROVAL_POLICIES.md`.

| Item | Behavior |
|------|----------|
| Business purpose | Require the right people to approve a financial commitment, with separation of duties and a full record of who decided under which policy version. |
| Trigger | PO submit or revise; invoice match with no blocking exception; requisition submit. |
| Required inputs | Entity, amount, project, requester and excluded users. Decision: `approve` or `reject`, with an optional comment; rejecting requires a non-blank comment. |
| Validation | A matching active policy must exist for the document type and amount, else 422 `no_approval_policy`. The decider needs `approvals:decide` (owner, finance controller, procurement manager, project manager), must not be excluded, must not have decided already on this request, must hold a pending slot of the current step, and project managers need access to the project. |
| State transitions | Request: `pending -> approved` (all steps done), `rejected` (any rejection; remaining steps become `skipped`), `cancelled` (superseded, entity cancelled or corrected, new blocking exception). `expired` exists but nothing sets it. Step slot: `pending -> approved`, `rejected`, `skipped`, `reassigned`. Lower step numbers complete first; slots with the same step number run in parallel. Final approval calls the entity handler (PO `approved`, invoice `approved`, requisition `approved`); rejection calls the reject handler (PO back to `draft`, or restored previous revision for a change order; invoice `rejected`; requisition `rejected`). |
| AI involvement | None. |
| Deterministic rules | `rules.matches`, `rules.check_decider`; amount range is min inclusive, max exclusive; the `vendor_approved` condition is fed from the vendor's status when a PO is submitted and when an invoice's approval is opened (unknown vendor counts as not approved; requisitions do not pass it); first matching active policy by `priority` then `policy_key`. The request stores a full snapshot of the policy (key, version, steps, amount). |
| Human decisions | Every approval and rejection; delegation (`POST /approvals/{id}/steps/{step_id}/reassign`). |
| Failure and retry | A refused decision returns 403 with the reason and is audited (`approval.decision_denied`, committed). Deciding on a finished request returns 409. Reminders and escalations are idempotent per day (dedupe keys). |
| Audit events | `approval.requested`, `approval.approved`, `approval.rejected`, `approval.cancelled`, `approval.reassigned`, `approval.decision_denied`; policy changes `approval_policy.created`, `.updated`, `.deactivated`; entity events `purchase_order.approved`, `purchase_order.rejected`, `invoice.approved`, `invoice.rejected`, `requisition.approved`, `requisition.rejected`. |
| Tests | `unit/test_approval_rules.py` (all); `integration/test_approvals.py` (all, including `::test_unapproved_vendor_policy_condition_is_applied`); `integration/test_purchase_orders_receiving.py::test_two_step_approval_for_12000_dollars`, `::test_scenario_7_unauthorized_approval_rejected_and_logged`, `::test_denied_eligible_approver_attempt_is_audited`; `approvals.spec.ts` (all 3). |

---

## 9. Accounting export

Code: `modules/accounting/` (`service.py`, `providers.py`, `router.py`), `workers/runner.py`.
Provider details are in `INTEGRATIONS.md`. Only a mock provider and a CSV mode exist; QuickBooks is
not implemented. No payment is ever initiated.

| Item | Behavior |
|------|----------|
| Business purpose | Hand an approved bill to the accounting system exactly once, and record the reference it returns. |
| Trigger | `accounting:export` (AP, finance, owner, admin): prepare, then export (push providers) or download CSV and manually confirm (CSV mode). |
| Required inputs | An `approved` invoice with: vendor mapped (`vendors.external_accounting_id`), every line's cost code (from the invoice line, else its PO line) mapped to a GL account (`cost_codes.external_mapping_json.gl_account`), invoice date, positive total, lines plus tax, shipping and discount equal to the total. Mappings are edited by finance, owner or admin (`accounting:mappings_manage`; audited as `accounting.vendor_mapped`, `accounting.cost_code_mapped`). |
| Validation | `build_preview` lists every reason an invoice cannot be exported. Prepare returns 422 with the issues if any exist. Export re-validates (mappings may have changed). Only `approved` invoices can be prepared (409); only `ready_for_export` invoices can be exported (409). Credit notes (non-positive totals) are not supported. The provider cannot be switched while an export is in progress or unresolved (409). |
| State transitions | Invoice: `approved -> ready_for_export -> exported`. Exported is set only when the provider returns an external reference. An exported invoice is locked. Sync event: `pending -> sending -> confirmed`, or `unknown` (timeout) or `failed` (permanent rejection). |
| AI involvement | None. |
| Deterministic rules | One sync event per invoice with idempotency key `bill:{invoice_id}`. Every attempt after the first calls `find_bill` with that key before `create_bill`. The database transaction is closed while the provider is called. Manual confirmation is refused in push mode, and CSV download marks nothing exported. CSV cells are neutralized against formula injection. |
| Human decisions | Prepare, export, retry, manual confirmation of the reference (CSV mode), mapping changes. |
| Failure and retry | Transient errors (timeout, 5xx) set the event `unknown` and re-queue the job with exponential backoff and jitter (base 15 s, cap 15 min, up to 5 attempts); the retry reconciles first. Permanent errors set `failed`, put the connection in `error`, notify the requester (`export_failed`), and can be retried from the invoice (the same key is reused). A repeated export call while a job is queued or running returns the same event. |
| Audit events | `invoice.ready_for_export`, `accounting.export_requested`, `accounting.export_retried`, `accounting.export_attempt_unknown` (integration actor), `accounting.export_failed` (integration actor), `invoice.exported` (includes `reconciled_existing_bill` and `manual`), `accounting.csv_downloaded`, `accounting.provider_changed`, `accounting.vendor_mapped`, `accounting.cost_code_mapped`. |
| Tests | `unit/test_accounting_rules.py` (both); `integration/test_accounting_export.py::test_clean_invoice_is_exported_once_end_to_end`, `::test_scenario_9_timeout_after_receipt_reconciles_instead_of_duplicating`, `::test_timeout_before_receipt_creates_exactly_one_bill`, `::test_permanent_rejection_is_visible_and_retryable`, `::test_only_approved_invoices_can_be_prepared_or_exported`, `::test_mapping_removed_after_prepare_blocks_export`, `::test_csv_mode_download_and_manual_confirmation`, `::test_provider_cannot_change_while_export_unresolved`; `integration/test_seed.py::test_seed_accounting_exports_once_and_is_idempotent`; `accounting.spec.ts` (all 3). |

---

## 10. Member, organization and settings administration

Code: `modules/organizations/` (`members.py`, `settings.py`, `router.py`), `modules/auth/router.py`,
migration `0011` (`account_tokens`).

| Item | Behavior |
|------|----------|
| Business purpose | Let an organization add people, change roles, reset passwords and set control tolerances without database access. |
| Trigger | `members:manage` (owner, admin) for members; `org:manage` for settings and organization details; a signed-in user for `POST /organizations`. |
| Invitations | `POST /organizations/current/members` creates an invited membership and returns a **one-time link** (valid 7 days). `POST .../members/{id}/invite-link` reissues it. The invitee opens the link and calls public `POST /auth/accept-invite` (password at least 12 characters), which activates the membership and signs them in. An existing user joins without a new password. **No e-mail is sent**; an administrator shares the link. |
| Role and status changes | `PATCH .../members/{id}`: not for yourself; only an owner can grant, change or remove the owner role; the last active owner cannot be demoted or disabled; an invited person cannot be set active directly; sessions for that organization are revoked on disable or role change, and open tokens are revoked on disable. |
| Password reset and change | `POST .../members/{id}/password-reset` returns a one-time link valid 24 hours; public `POST /auth/reset-password` sets the password and ends every session. `POST /auth/change-password` (signed in) ends the user's other sessions. Tokens are single-use, stored as SHA-256 hashes and shown once. |
| Creating an organization | `POST /organizations` (signed in; `ALLOW_ORGANIZATION_SIGNUP`, default true): the creator becomes owner and the default approval policies are installed. |
| Settings | `GET /organizations/current/settings` (`org:read`); `PUT` needs `org:manage` and a reason. Ranges: price tolerance percent 0 to 50, price tolerance amount 0 to 100000, quantity tolerance percent 0 to 50, matching and extraction rounding tolerance 0 to 10, over-receipt tolerance percent 0 to 50, critical confidence threshold 0.5 to 1. `PATCH /organizations/current` edits name, legal name and time zone. |
| AI involvement | None. |
| Audit events | `member.invited`, `member.invite_reissued`, `member.updated`, `member.password_reset_issued`, `member.invite_accepted`, `auth.login_via_invite`, `auth.password_reset`, `auth.password_changed`, `organization.created`, `organization.updated`, `organization.settings_changed`. |
| Tests | `integration/test_members.py::test_invite_accept_and_sign_in`, `::test_existing_user_joins_without_new_password`, `::test_role_and_status_rules`, `::test_owner_role_is_protected`, `::test_password_reset_and_change`, `::test_create_organization`, `::test_control_settings_are_validated_audited_and_used`, `::test_last_active_owner_rule_in_service`. |

---

## Differences from the spec (`CLAUDE.md`)

These are deliberate or incidental differences between what was specified and what is built.

| Spec | As built |
|------|----------|
| `POST /invoices/{id}/extract`, `/submit-for-approval`, `/documents/{id}` flow | Extraction is on documents (`POST /documents/{id}/process`); invoices are created from a reviewed document (`POST /invoices/from-document`). Approval opens automatically after a clean match. |
| Invoice states `received`, `extracting`, `needs_review`, `void` | Defined but never set by code. Extraction and review state lives on the document. Invoices start at `matching`. |
| `two_way` match type | Defined, not produced (`three_way` and `non_po` only). |
| Delivery states `draft`, `submitted`; `POST /deliveries/{id}/confirm` | Deliveries are created `confirmed`. No confirm endpoint. `dispute` and `reverse` exist. |
| `POST /requisitions/{id}/approve` and `/reject` | Requisition approval uses `/approvals/{id}/decision`; PO and invoice approvals also have their own approve and reject routes that call the same engine. |
| Duplicate check uses amount and currency as evidence (section 4.8) | Duplicate test is vendor plus normalized invoice number only; total is shown as evidence. A duplicate is not detected until the vendor is resolved. |
| PO send by email, PO PDF | "Mark as sent" only. |
| Matching, receiving and extraction thresholds "configurable" | Now configurable: `GET/PUT /organizations/current/settings` (PUT needs `org:manage` and a reason; ranges validated; audited as `organization.settings_changed` with before, after and the new matching policy version). See section 10. |
