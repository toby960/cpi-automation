# Approval Policies

How approval policies are installed, selected, versioned and changed, and how separation of duties,
delegation, reminders and escalation behave. Values are quoted from
`backend/app/modules/approvals/rules.py` (`DEFAULT_POLICIES`, `demo_steps`),
`reminders.py`, `service.py` and `router.py`. These are **demo defaults** (CLAUDE.md §5.6, decision
D-14); a pilot customer must confirm or replace them (see `PILOT_ONBOARDING.md`).

## 1. Concepts

| Term | Meaning |
|------|---------|
| Policy | A versioned row: `policy_key`, `name`, `document_type` (`purchase_order`, `invoice`, `requisition`), `priority`, `conditions`, `steps`, `due_hours`, `active`, `version`. |
| Conditions | `min_amount` (inclusive, default 0), `max_amount` (**exclusive**, optional), `non_po` (true or false), `project_ids` (list), `vendor_approved` (true or false; see section 3). Unknown condition names are rejected. |
| Step | `{step, any_of_roles, project_scoped, count}`. Steps with the same number run in parallel and all must approve; lower numbers finish first. `count` asks for that many distinct people in the step (API allows 1 to 5). `project_scoped` means a project manager must be assigned to (or manage) the request's project. |
| Approval request | Created when a PO is submitted or revised, an invoice matches cleanly, or a requisition is submitted. It stores the policy ID, version and a full snapshot of the policy and amount. |
| Allowed approver roles | Only roles holding `approvals:decide`: `owner`, `finance_controller`, `procurement_manager`, `project_manager`. `admin`, `ap_specialist`, `auditor` and `site_supervisor` are rejected at policy-save time. |

## 2. Default policies

Installed per organization (section 4). Policy keys, names and priorities are exact.

### Purchase orders and invoices (amount tiers)

The same four tiers exist for both document types. Keys are `purchase_order-<tier>` and
`invoice-<tier>`; names are `PO <range>` and `Invoice <range>`. All four have no `non_po`
condition, so they apply to PO-linked invoices.

| Tier key | Amount (USD) | Priority | Step 1 | Step 2 |
|----------|--------------|----------|--------|--------|
| `under-1000` | `0` up to below `1000` | 20 | procurement manager, project manager **or** owner (project-scoped) | none |
| `1000-5000` | `1000` up to below `5000` | 30 | project manager **or** owner (project-scoped) | none |
| `5000-15000` | `5000` up to below `15000` | 40 | project manager **or** owner (project-scoped) | finance controller **or** owner |
| `15000-plus` | `15000` and above | 50 | owner | none |

Notes:

- Boundaries: `999.99` falls in the first tier, `1000.00` in the second, `4999.99` in the second,
  `5000.00` in the third, `14999.99` in the third, `15000.00` in the fourth.
- Role mapping (D-14): "Department manager" is procurement manager, project manager or owner;
  "CFO/owner" is the owner.
- In the $5,000 to $14,999.99 tier the two steps need two different people, so one owner cannot
  satisfy both steps alone.
- Project-scoped means a project manager can act only on projects they manage or are assigned to.
  The owner and procurement manager are not project-scoped roles.

### Invoices without a PO (separate route)

Selected when the invoice has no linked purchase order (`non_po: true`), for example after a finance
user confirms it as non-PO. They have lower priority numbers than the tiers, so they are tried first.

| Key | Name | Priority | Conditions | Steps |
|-----|------|----------|------------|-------|
| `invoice-non-po-large` | Non-PO invoice $15,000 and above | 5 | `non_po: true`, `min_amount: 15000` | step 1: finance controller; step 2: owner |
| `invoice-non-po` | Non-PO invoice below $15,000 | 10 | `non_po: true`, `max_amount: 15000` | step 1: finance controller **or** owner |

### Requisitions

| Key | Name | Priority | Conditions | Steps |
|-----|------|----------|------------|-------|
| `requisition-default` | Requisition review | 10 | none (any amount, including 0) | step 1: project manager, procurement manager **or** owner (project-scoped) |

The amount is the requisition's estimated total (quantity x estimated unit price). The requester
and the submitter are excluded from approving.

### Timing

Defaults do not set `due_hours`, so the column default applies: **48 hours** per step. Custom
policies can set 1 to 720 hours.

## 3. How a policy is selected

1. `select_policy` loads the organization's **active** policies for the document type, ordered by
   `priority` ascending, then `created_at` (oldest first), then `policy_key`. Saving a policy whose
   priority equals that of an active policy of the same document type with overlapping conditions is
   refused (422), so ties are not left to the tie-break (QA APR-07).
2. The first policy whose conditions all match the request wins: `amount >= min_amount`,
   `amount < max_amount`, `non_po` equal (if set), `project_ids` contains the project (if set),
   `vendor_approved` equal (if set). The vendor's approval status is passed when a PO is submitted
   and when an invoice's approval is opened (an unknown vendor counts as not approved); requisitions
   do not pass it, so they are treated as approved-vendor. Test:
   `integration/test_approvals.py::test_unapproved_vendor_policy_condition_is_applied`.
3. If no policy matches, submission fails with 422 `no_approval_policy` ("An administrator must
   configure one"). Nothing is approved by default.
4. Amount thresholds are in the organization's default currency. A request in another currency is
   refused with 422 `no_approval_policy` until currency conversion exists (QA APR-15; entity modules
   also refuse foreign-currency documents, TRIAGE decision 10).

Examples (both document types): a $12,000 PO or PO-linked invoice needs a project manager (or the
owner) on step 1, then a finance controller (or the owner, if a different person) on step 2. A
$20,000 non-PO invoice needs the finance controller, then the owner.

## 4. Installation and versioning

**Installation.** `ensure_default_policies` adds any default whose `policy_key` the organization
does not have in any version or state, at version 1, active. It runs lazily on first policy
selection, on `GET /approval-policies`, on `POST /approval-policies`, and in the seed backfill. A
default that an administrator has deactivated or edited is not re-added or overwritten (the key
still exists). Newly introduced defaults appear automatically.

**Versioning.** Editing a policy (`PUT /approval-policies/{id}`) inserts a new row with the same
`policy_key` and `version + 1`, and sets the old row inactive in the same transaction. Only the
active version can be edited (409 otherwise). Each approval request keeps the policy ID, version
and snapshot it was created with, so changing a policy does not alter requests in flight or their
history (`integration/test_approvals.py::test_policy_versioning_does_not_rewrite_existing_requests`:
a v1 request keeps its 2 steps while new submissions use v2). Approval audit rows record
`policy` and `policy_version`.

**Deactivation.** `POST /approval-policies/{id}/deactivate` sets `active = false` (409 if that
version is already inactive; the audit row has before/after snapshots). If this leaves a document
type or amount range with no matching policy, submissions in that range fail until another policy is
created or the policy is restored.

**Reactivation.** `POST /approval-policies/{id}/reactivate` restores a deactivated policy as a new
version (latest + 1) with the same key, after re-running all save validations (409 if the key
already has an active version). Audited as `approval_policy.reactivated`; owners and finance are
notified (QA APR-08).

## 5. Separation of duties

Enforced in `approvals/rules.py::check_decider` and in the entity services that build the excluded
set when a request is opened.

| Rule | Who is excluded or limited |
|------|----------------------------|
| Purchase order | The PO creator and the user who submitted that revision (a change order has its own submitter). |
| Requisition | The requester and the submitter. |
| Invoice | The invoice creator; anyone who corrected it (`invoice.corrected` audit entries); anyone who accepted the extraction on its source document (`document.extraction_reviewed`); anyone who confirmed it as a non-PO invoice (`invoice.non_po_confirmed`, QA APR-05: whoever waived the PO requirement cannot also be the approver). The set is rebuilt when matching opens a fresh request after a correction. |
| One decision per person | A user who already decided on a request cannot decide on it again (so one person cannot fill two steps). |
| Role | Only `approvals:decide` roles; the user's role must be in the pending slot's role list. `admin` has no approval permission. |
| Project scope | For a project-scoped slot, a project manager must have access to the request's project. Other roles are not limited. |
| Order | Only slots in the lowest pending step can be decided. |
| Exception acceptance | Accepting a price/quantity variance does **not** bar the same finance user from approving the invoice (D-44). Confirming non-PO does (above). |
| Current facts | The final approval of an invoice re-evaluates matching; if a new unaccepted blocking finding exists (for example a delivery was reversed), the decision is refused with 409 (QA INV-03). |
| Corrections | Any invoice correction or new blocking exception cancels the active request; approvals never carry over to changed data. |

Not implemented: the spec's rule that the user who edits a vendor's sensitive financial details
cannot approve the related payment (vendor bank details are out of scope and not stored).

Refused decisions return 403 with the reason and are recorded as `approval.decision_denied`
(committed even though the request fails). This includes users whose role has no approval
permission at all (site supervisor, AP specialist, auditor, admin): the decision routes use
`approvals/dependencies.py::require_audited_decision` instead of the plain permission check, so
scenario 7 attempts are logged with `missing_permission` (QA APR-04). Not audited as denials: a
repeat of the same decision after the request completed (returns 200 with the current state,
idempotent) and a decision on a request that is no longer pending (403 "Not awaiting approval")
(QA APR-10). A missing rejection reason returns 422 `decision_reason_required`.

## 6. Delegation and reassignment

`POST /approvals/{request_id}/steps/{step_id}/reassign` with `user_id` and a reason of at least 3
characters.

- **Who can delegate:** a holder of `approvals:reassign` (owner, admin, finance controller), the
  person the slot is already assigned to, or a currently eligible approver for that slot.
- **Who can receive:** an active member (active user) of the organization whose role is in that
  step's role list, who has access to the project (project managers), who is not on the request's
  excluded list, who has **not already decided** on this request (they could never act; QA APR-03),
  who does not already hold another pending slot of it, and who is not already the slot's holder
  (no-op). Refusals return 422 `reassign_target_invalid`.
- **Effect:** the original slot becomes `reassigned`; a new slot is created for that named user at the
  same step. For the current step it keeps the original `due_at` and the delegate is notified
  (`approval_requested`); for a later step the due date is set and the delegate notified when that
  step becomes current (QA APR-09). The action is audited as `approval.reassigned` with the target
  and reason.

**Re-routing a stuck request.** `POST /approvals/{request_id}/reroute` with a reason (owner, admin or
finance controller, i.e. `approvals:reassign`) cancels the pending request ("Re-routed: reason") and
opens a fresh one for the same record and revision, routed by the policies active now, with the same
requester/editor exclusions. Earlier decisions do not carry over. Audited as `approval.rerouted`
(old and new request ids, policies). Use it after fixing a policy that can no longer be completed,
e.g. because an approver left (QA APR-03).
- Delegation never widens authority: the role requirement and separation-of-duties checks still
  apply when the delegate decides.

## 7. Reminders and escalation

Implemented in `approvals/reminders.py`; the worker runs the sweep every 15 minutes
(`SWEEP_EVERY_SECONDS = 900`), and `make remind` runs it once on demand.

| Event | When | To whom | Dedupe |
|-------|------|---------|--------|
| Step requested | When a step becomes current | Users eligible for the step (`approval_requested`) | Once per request and step |
| Reminder | The current step's `due_at` has passed (48 h after activation with default policies) | Users still eligible for the current step (`approval_reminder`) | Once per request, step and 24-hour period counted from `due_at` (not the UTC calendar day); at most 7 periods |
| Escalation | The step is overdue by at least the policy's own `due_hours` (48 h by default, so 96 h after activation) | All active owners and finance controllers (`approval_escalation`) | Same periods as reminders; at most 7 |
| Overdue exception | Same time as escalation | Exception queue: type `approval_overdue`, severity medium, non-blocking | Cleared automatically when the request completes |
| Outcome | Request approved or rejected | The requester (`approval_approved`, `approval_rejected`) | Once per request and outcome |
| Policy changed | A policy is created, updated, deactivated or reactivated (including by an admin) | Active owners and finance controllers, except the actor (`policy_changed`) | Once per policy and action (TRIAGE decision 2) |

Running the sweep repeatedly within a period sends nothing more
(`integration/test_approvals.py::test_reminders_are_idempotent_and_escalate`,
`integration/test_approval_policy_fixes.py::test_reminders_dedupe_by_period_not_utc_day`). Message
times are shown in the organization's timezone. Notification titles name the record and use the
formatted amount (`Approval needed: PO PO-2026-0008 ($6,000.00)`); "approval needed" and reminder
notifications are marked read when the request completes (QA APR-12, APR-14). Emails go through the
outbox to the mock email provider; no real email is sent in this build.

## 8. How an administrator changes policies

Requires `approval_policies:manage`: **owner and admin** only. The finance controller can view
policies but not change them (`approvals.spec.ts::approval policies are visible; only owners/admins
can edit`).

### In the app (Settings, Approval policies)

- The page lists active purchase order, invoice and requisition policies with their ranges,
  steps and hours per step.
- **Create** and **Deactivate** are available to an owner or admin (a confirmation dialog appears for
  deactivation).
- **Edit** (or create) lets an owner or admin set the name, priority (lower is checked first), hours
  to decide each step, the from amount (inclusive) and up-to amount (exclusive, blank for no
  limit), "Applies to" for invoices (PO and non-PO, with a PO, or non-PO only), and "Vendor" for
  purchase orders and invoices (any vendor, approved vendors, or unapproved or unknown vendors).
  Each slot has a step number, "Approvals needed" (1 to 5 distinct people), the allowed roles and
  the "PM must be on the project" flag; slots can be added or removed. Saving an edit creates
  version + 1; requests already in progress keep their version.
- Test: `integration/test_approvals.py::test_step_needing_two_distinct_approvers_and_deactivation`
  (an invoice policy needing two finance controllers; the same person cannot fill both slots;
  after deactivation the default tiers apply again).

### By API

| Action | Call | Notes |
|--------|------|-------|
| List | `GET /api/v1/approval-policies?include_inactive=true` | Requires `approvals:read`. |
| Create | `POST /api/v1/approval-policies` | Body: `name` (3 to 200 chars), `document_type`, `priority` (0 to 1000), `conditions`, `steps` (1 to 10), `due_hours` (1 to 720, default 48). The key is generated as `custom-<8 hex>`. |
| Update | `PUT /api/v1/approval-policies/{id}` | Same body; creates the next version. |
| Deactivate | `POST /api/v1/approval-policies/{id}/deactivate` | 409 if already inactive. |
| Reactivate | `POST /api/v1/approval-policies/{id}/reactivate` | New version of a deactivated policy. |

Validation (`rules.validate_policy`, `router._check_policy`; all failures are 422
`approval_policy_invalid`, never 500 — QA APR-01/02/03/07):

- Conditions are a typed model (`rules.PolicyConditions`, unknown keys rejected):
  `min_amount`/`max_amount` finite non-negative decimals with at most 2 decimals and 14 integer
  digits (`"abc"`, `"NaN"`, `"Infinity"`, `"1e30"`, lists are refused; `null` means "no bound");
  `non_po` and `vendor_approved` real JSON booleans (`"false"`, `"no"` are refused); `project_ids` a
  list of distinct UUIDs of existing projects. `max_amount` must be greater than `min_amount`.
  `non_po` is only accepted on invoice policies. Conditions are stored normalized (decimal strings,
  booleans).
- At least one step; every step needs at least one role, all from the approver roles above, without
  duplicates; step numbers and counts start at 1.
- The steps must be completable: every slot (each `count`) needs a different active member holding
  one of its roles, because a person decides only once per request (bipartite matching,
  `rules.unfillable_reason`). An owner -> owner chain with one owner, or `count: 5` controllers with
  one controller, is refused. Project assignment is not considered at save time.
- No other active policy of the same document type may have the same priority and overlapping
  conditions.

Every change is audited (`approval_policy.created`, `approval_policy.updated`,
`approval_policy.deactivated`, `approval_policy.reactivated`, all with before and after).

### Recommended procedure for a pilot

1. Export the current list (`GET /approval-policies?include_inactive=true`) and record the
   customer's real thresholds and approvers.
2. Edit the tiers (or create custom policies with a lower priority number than the defaults, for
   example for one project or cost-sensitive vendor) and deactivate defaults that do not apply.
3. Confirm that every amount range for each document type has exactly the intended policy
   (no gap, no overlap you did not intend; overlaps are resolved by priority).
4. Submit test POs and invoices at each boundary and check the approvers shown.

## 9. Known limitations

- Conditions on budget variance, cost code or category, and exception severity (CLAUDE.md §5.6) are
  not implemented. Only amount, non-PO, and project are.
- The editor cannot set `project_ids` conditions (use the API).
- `expired` is a defined request status but nothing sets it; overdue requests are escalated, not
  expired.
- Reminder and escalation times depend on the worker running; without it nothing is sent.
- Policy feasibility is checked when a policy is saved; members leaving later can still strand a
  request. Re-route it (section 6) after fixing the policy; the escalation sweep flags it.
- `GET /approvals?scope=mine` evaluates every pending request in scope in Python (correct totals,
  linear cost); `scope=all` pages in SQL.

## 10. Test references

- `unit/test_approval_rules.py::test_demo_thresholds[...]` (every boundary for both document types),
  `::test_non_po_invoices_use_a_separate_route`, `::test_all_default_policies_are_valid`,
  `::test_roles_without_decision_authority_cannot_be_approvers[...]`, `::test_invalid_policies_rejected[...]`,
  `::test_project_condition`, `::test_sequential_steps_only_current_step_can_act`,
  `::test_scenario_7_and_admin`, `::test_separation_of_duties`, `::test_project_scoped_step`,
  `::test_parallel_step_and_personal_assignment`, `::test_nothing_pending`.
- `integration/test_approvals.py::test_invoice_two_step_approval_with_notifications`,
  `::test_scenario_7_site_supervisor_cannot_approve_12000_invoice`,
  `::test_person_who_corrected_invoice_cannot_approve`, `::test_rejection_stops_workflow`,
  `::test_non_po_invoice_routes_to_controller`, `::test_policy_versioning_does_not_rewrite_existing_requests`,
  `::test_unapproved_vendor_policy_condition_is_applied`, `::test_step_needing_two_distinct_approvers_and_deactivation`, `::test_admin_can_configure_but_not_decide`, `::test_reassignment_to_eligible_peer`,
  `::test_reminders_are_idempotent_and_escalate`, `::test_parallel_steps_custom_policy`.
- `frontend/e2e/approvals.spec.ts` (three tests).
