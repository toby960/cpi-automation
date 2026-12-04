# API Guide

Base path: `/api/v1`. OpenAPI: `/api/v1/openapi.json`, interactive docs at `/api/v1/docs`.

## Authentication and CSRF

1. `POST /auth/login` with `{"email", "password"}`. The response sets two cookies:
   - `cpa_session`: HttpOnly, SameSite=Lax, Secure outside dev/test. The browser sends it automatically.
   - `cpa_csrf`: readable by the SPA.
2. Every **unsafe** request (POST/PUT/PATCH/DELETE) on an authenticated route must send
   `X-CSRF-Token: <value of cpa_csrf>`. Missing or wrong → `403 csrf_failed`.
3. `POST /auth/logout` revokes the session server-side.
4. Failed logins always return `401 "Invalid email or password"` (no account enumeration).
   Too many failures → `429 rate_limited`.

## Organization context

The session has one **active organization**. All business data is scoped to it server-side.
Organization IDs sent by the client are never trusted without a membership check.

- `GET /users/me`: user, active organization, role, permissions, all memberships.
- `POST /auth/switch-organization` `{"organization_id"}`: 404 if not a member (same response as nonexistent).
- No active organization → `403 no_active_organization`.

## Errors

```json
{"error": {"code": "permission_denied", "message": "…", "request_id": "…", "details": …}}
```

| Status | Code | Meaning |
|--------|------|---------|
| 401 | `unauthenticated` | No or invalid session |
| 403 | `permission_denied` | Same organization, insufficient permission |
| 403 | `csrf_failed` | Missing or invalid CSRF header |
| 404 | `not_found` | Missing **or belongs to another organization** (D-11) |
| 409 | `conflict` | Duplicate or concurrent modification |
| 413 | `payload_too_large` | JSON (non-form) request body over 1 MB; uploads have their own limit |
| 422 | `validation_error` | Field errors in `details` (input values are never echoed). Also: NUL characters in the path, query or JSON body; money above 9,999,999,999,999,999.99 or quantities/unit prices at or above 1e14; values the database refuses (D-73) |
| 422 | `invalid_reference` | A referenced record does not exist in your organization |
| 429 | `rate_limited` | Throttled |
| 500 | `internal_error` | Generic. Quote the `request_id` (also in the `X-Request-ID` header) to support |

## Lists

`?limit=` (1–200, default 50), `&offset=` (0–1,000,000), and `&sort=field` or `&sort=-field`.
Sort fields are allowlisted per endpoint, and an unknown field returns 422 with the allowed list.
The response is `{"items": [...], "total", "limit", "offset"}`.

## Money

Monetary amounts and quantities are **decimal strings** in requests and responses (`"12000.00"`).
JSON numbers with fractions are rejected for money fields.

## Endpoints implemented

| Method | Path | Permission |
|--------|------|------------|
| GET | `/health`, `/health/ready` | public |
| POST | `/auth/login` | public |
| POST | `/auth/logout`, `/auth/switch-organization` | signed in |
| GET | `/users/me` | signed in |
| GET | `/organizations/current` | `org:read` |
| GET | `/organizations/current/members` | `members:read` |
| GET, POST | `/projects` | `projects:read`, `projects:manage` |
| GET, PATCH | `/projects/{id}` | `projects:read` (+ assignment for PM/site), `projects:manage` |
| GET, POST | `/projects/{id}/members` | `projects:read`, `projects:manage` |
| DELETE | `/projects/{id}/members/{user_id}` | `projects:manage` |
| GET | `/projects/{id}/budget`, `/projects/{id}/budget/history` | `budgets:read` |
| POST | `/projects/{id}/budget-revisions` | `budgets:manage` |
| GET, POST / GET, PATCH | `/vendors`, `/vendors/{id}` | `vendors:read`, `vendors:manage` |
| GET | `/vendors/{id}/activity` (recent POs, invoices if `invoices:read`, audited vendor events). `remit_to_address` and `external_accounting_id` can only be set by owner/finance controller (D-78) | `vendors:read` |
| GET, POST / GET, PATCH | `/materials`, `/materials/{id}` | `materials:read`, `materials:manage` |
| GET, POST / GET, PATCH | `/cost-codes`, `/cost-codes/{id}` | `cost_codes:read`, `cost_codes:manage` |
| GET | `/reports/dashboard` | `org:read` (each metric also needs its read permission) |
| POST | `/documents` (multipart: `file`, `document_type`, `process`) | `documents:upload` |
| GET | `/documents`, `/documents/{id}`, `/documents/{id}/content`, `/documents/{id}/extractions` | `documents:read` (all), or `documents:upload` (own uploads only) |
| POST | `/documents/{id}/process`, `/documents/{id}/review` | `documents:review` |

| GET, POST | `/purchase-orders` (`?status=&project_id=&vendor_id=&receivable=true`) | `purchase_orders:read`, `purchase_orders:manage` (+ `Idempotency-Key`) |
| GET, PATCH | `/purchase-orders/{id}` (PATCH: draft only) | `purchase_orders:read` (project-scoped for PM/site), `purchase_orders:manage` |
| POST | `/purchase-orders/{id}/submit · send · acknowledge · revise · cancel · close` | `purchase_orders:manage` |
| POST | `/purchase-orders/{id}/approve · reject` | `purchase_orders:approve` **and** the PO's approval policy |
| GET, POST | `/deliveries` | `receiving:read`, `receiving:create` (+ `Idempotency-Key`) |
| GET | `/deliveries/{id}` | `receiving:read` |
| POST | `/deliveries/{id}/reverse` | `receiving:reverse` |
| POST | `/deliveries/{id}/dispute` | `receiving:create` |

| GET, POST | `/invoices` (`?status=&q=&vendor_id=&purchase_order_id=`) | `invoices:read`, `invoices:manage` |
| POST | `/invoices/from-document` `{document_id}` | `invoices:manage` (document must be reviewed or cleanly extracted) |
| GET, PATCH | `/invoices/{id}` (PATCH re-runs matching) | `invoices:read` (project-scoped for PM), `invoices:manage` |
| POST | `/invoices/{id}/match · reject` | `invoices:manage` |
| GET | `/exceptions` (`?state=open\|closed\|all&exception_type=&severity=&assigned_to=me\|unassigned&min_amount=&older_than_days=`) | `exceptions:read` |
| GET | `/exceptions/{id}` (includes `allowed_resolutions` for the caller) | `exceptions:read` |
| POST | `/exceptions/{id}/assign · waiting · resolve` | `exceptions:resolve` (+ `exceptions:accept_financial` for financial codes) |

| GET | `/approvals?scope=mine\|all&status=pending\|completed\|all` | `approvals:read` |
| GET | `/approvals/{id}` (includes `can_decide` and `reason` for the caller) | `approvals:read` |
| POST | `/approvals/{id}/decision` `{decision: approve\|reject, comment}` | `approvals:decide` + the request's policy and SoD |
| POST | `/approvals/{id}/steps/{step_id}/reassign` `{user_id, reason}` | `approvals:reassign`, or the step's current approver |
| POST | `/invoices/{id}/approve` `{decision, comment}` | as above (convenience) |
| GET, POST | `/approval-policies` (`?include_inactive=true`) | `approvals:read`, `approval_policies:manage` |
| PUT | `/approval-policies/{id}` (creates the next version) | `approval_policies:manage` |
| POST | `/approval-policies/{id}/deactivate` | `approval_policies:manage` |
| GET | `/notifications` (`?unread_only=true`) | signed in, own notifications only |
| POST | `/notifications/{id}/read`, `/notifications/read-all` | signed in |

| GET, POST | `/requisitions` (`?status=&mine=true`) | `requisitions:read`, `requisitions:create` |
| GET, PATCH | `/requisitions/{id}` (PATCH: draft / needs information only) | `requisitions:read` (project-scoped), `requisitions:create` |
| POST | `/requisitions/{id}/submit · cancel` | `requisitions:create` (requester or procurement) |
| POST | `/requisitions/{id}/request-information` | `requisitions:review` |
| POST | `/requisitions/{id}/rfqs`, `/rfqs/{id}/send`, `/rfqs/{id}/cancel` (draft only) | `sourcing:manage` |
| POST | `/requisitions/{id}/quotations`, `/requisitions/{id}/quotations/from-document` | `sourcing:manage` |
| POST | `/quotations/{id}/lines/{line_id}/map` | `sourcing:manage` |
| POST | `/requisitions/{id}/select-quotation` `{quotation_id, reason?}` | `sourcing:manage` |
| POST | `/requisitions/{id}/convert` `{version}` → draft PO | `sourcing:manage` |

Requisition approval goes through `/approvals/{id}/decision` (the request id is in `approval_request_id`).

| GET | `/invoices/{id}/export-preview` → bill payload, issues, allowed actions, latest sync event | `accounting:read` |
| POST | `/invoices/{id}/prepare-export` `{version}`: approved → ready_for_export (422 with `details.issues` if mappings are incomplete) | `accounting:export` |
| POST | `/invoices/{id}/export` → 202; queues the push. Repeat calls return the same event. | `accounting:export` |
| POST | `/invoices/{id}/export/manual-confirm` `{version, external_reference}` (CSV mode only) | `accounting:export` |
| GET | `/accounting/status`, `/accounting/exports` (`?status=`), `/accounting/mappings` | `accounting:read` |
| GET | `/accounting/exports.csv` (does not mark anything exported) | `accounting:export` |
| PUT | `/accounting/connection` `{provider: mock|csv}`; `/accounting/mappings/vendors/{id}` `{external_accounting_id}`; `/accounting/mappings/cost-codes/{id}` `{gl_account}` | `accounting:mappings_manage` |

Export errors: `409 export_not_allowed` (wrong state, wrong mode, already exported) and
`422 accounting_mapping_incomplete`. Sync event status: `pending`, `sending`, `unknown` (timed out;
the next attempt reconciles by key), `confirmed` or `failed` (retry from the invoice).

## Idempotency

Send `Idempotency-Key: <8–100 safe characters>` on `POST /purchase-orders` and `POST /deliveries`.
A retry with the same key and body returns the original response (`Idempotent-Replayed: true`). The
same key with a different body returns `409`.

## Purchase orders

- Every state action body includes `version`; a stale version returns `409`. An illegal state change
  returns `409 invalid_state_transition`.
- `approval_state` in the PO detail tells the caller whether **they** can approve, and if not, why.
- Receiving errors: `422 receiving_rule_violation` (quantities or units), `422 over_receipt` (retry
  with `over_receipt_reason` if you hold `receiving:override`), `409` if the PO is not receivable.

## Documents

- Upload returns `201` with `{document, duplicate: false}`, or `200` with `duplicate: true` when an
  identical file already exists in the organization. Errors: `413` too large, `415` not
  PDF/PNG/JPEG, `422 unsafe_file`, `429` rate limited.
- `processing_status`: `uploaded → queued → processing → extracted | needs_review → completed`,
  or `failed` (with `last_error_safe`). Failed documents can be re-queued with `/process`, which is
  idempotent while a job is queued.
- Review body: `{"base_extraction_id", "decision": "accept"|"reject", "data": {...}, "reason"}`.
  `base_extraction_id` must be the latest extraction (otherwise `409`). Accepting amounts that do
  not reconcile, or rejecting, requires `reason`.

## Updates and concurrency

`PATCH` bodies must include the `version` you loaded. If someone saved in between, the response is
`409 conflict` with `details.current_version`. Reload and reapply. A PATCH that changes nothing does not
bump the version or write an audit row. Request bodies reject unknown fields, including
`organization_id` and `id`.

## Reports (Phase 9)

| Method | Path | Permission |
|--------|------|------------|
| GET | `/reports/dashboard` (sections the caller cannot see are `null`) | `org:read` |
| GET | `/reports/ap-aging` `?as_of=YYYY-MM-DD&include_exported=true` | `reports:read` (project-scoped) |
| GET | `/reports/project-spend` `?project_id=` | `reports:read` (project-scoped) |
| GET | `/reports/po-fulfillment` `?open_only=true` | `reports:read` (project-scoped) |
| GET | `/reports/processing-performance` `?days=7..366` (default 90) | `reports:read`, organization-wide roles only |
| GET | `/reports/vendor-performance` | `reports:read`, organization-wide roles only |
| GET | `/reports/<name>.csv` for each of the five reports above | as above; audited `report.exported` |

Rates are `{numerator, denominator, percent, sufficient_data}`; durations are
`{count, median_hours, average_hours, sufficient_data}`. `percent` / `median_hours` are `null` when the
sample is too small. Definitions are in docs/REPORTING.md.

## Members, accounts and settings (completion pass)

| Method | Path | Permission |
|--------|------|------------|
| POST | `/organizations/current/members` `{email, full_name, role}` → one-time `link` | `members:manage` (owner, finance_controller, procurement_manager, project_manager: owners only) |
| PATCH | `/organizations/current/members/{membership_id}` `{role?, status?: active|disabled, reason?}` | `members:manage` (members holding or receiving an approval-authority role: owners only) |
| POST | `/organizations/current/members/{membership_id}/invite-link` → one-time `link` | `members:manage` (approval-authority roles: owners only) |
| POST | `/organizations/current/members/{membership_id}/password-reset` → one-time `link` (422 if the person belongs to another organization) | owners only |
| POST | `/auth/accept-invite` `{token, password?, full_name?}` (public; signs in; `password` = the existing account's current password when the email already has one) | link |
| POST | `/auth/reset-password` `{token, password}` (public; ends all sessions) | link |
| POST | `/auth/change-password` `{current_password, new_password}` | signed in |
| POST | `/organizations` `{name, legal_name?, timezone, default_currency}` (caller becomes owner) | signed in; `ALLOW_ORGANIZATION_SIGNUP` (default off in staging/production); at most `MAX_OWNED_ORGANIZATIONS` |
| PATCH | `/organizations/current` `{name?, legal_name?, timezone?}` | `org:manage` |
| GET, PUT | `/organizations/current/settings` (PUT: full settings + `reason`) | `org:read`, `org:manage` |
| GET | `/exceptions/assignees` | `exceptions:resolve` |
| GET | `/exceptions/{id}/supplier-message` (template draft) | `exceptions:resolve` |
| POST | `/exceptions/{id}/contact-supplier` `{recipient, subject, body}` | `exceptions:resolve` |
| GET | `/exceptions/{id}/communications` | `exceptions:read` |

Invalid, used, revoked and expired links all return `400 invalid_token` with the same message.
Membership rule violations return `422 member_rule_violation`.
