# Security and privacy

Status of the Phase 10 security review (2026-12-03) of the demo build. "Verified" means an
automated test or a recorded check exists; anything else is stated as a gap. This is an internal
engineering review, not a penetration test or a compliance certification.

## Summary

| Area | Status | Evidence |
|------|--------|----------|
| Tenant isolation | Verified | Composite `(organization_id, id)` foreign keys (D-10); every query filters the organization; cross-tenant test discovers **every** ID route from the OpenAPI schema and requires 404 (`test_cross_tenant_routes.py`, `test_every_id_route_is_covered`); report filters by foreign IDs return nothing (`test_other_tenant_cannot_read_reports_by_id`) |
| Polymorphic lookups | Fixed in Phase 10 | Approval labels used `entity_id` without a tenant check; now `get_in_org` (`app/core/tenancy.py`), tested |
| Permissions (RBAC) | Verified | Fixed role enum; matrix generated into [PERMISSIONS.md](PERMISSIONS.md) and tested for drift and invariants (admin cannot decide money, auditor read-only, site supervisor sees no financials); scenario 7 at API and UI level |
| Project scope | Verified | PM and site supervisor see only assigned/managed projects (master data, POs, deliveries, invoices, requisitions, reports); mutation checks recorded in IMPLEMENTATION_PLAN |
| Separation of duties | Verified | D-44; requester, creators, correctors and extraction reviewers excluded; one decision per person per request |
| Authentication | Verified | argon2id passwords; server-side sessions (token hashed at rest, 8 h expiry); HttpOnly, SameSite=Lax cookie, `Secure` outside development; double-submit CSRF token on unsafe methods; generic error on any failure (no account enumeration); passwords at least 12 characters |
| Brute force | Fixed in Phase 10 | Failed sign-ins limited per email (5) and per IP (20) in 15 min, shared by all API processes through `rate_limit_events` (keys SHA-256 hashed, pruned after a day); `test_login_lockout_is_shared_between_processes` |
| HTTP headers | Added in Phase 10 | Every API response: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, COOP/CORP `same-origin`, `Permissions-Policy`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`; HSTS in staging/production; interactive API docs disabled in staging/production (`test_hardening.py`) |
| File uploads | Verified | Size limit (`DOCUMENT_MAX_UPLOAD_MB`, 25); type decided by content sniffing (PDF/PNG/JPEG only), not the name or header; PDFs with JavaScript, launch actions, embedded files, rich media or XFA rejected; filenames sanitised; per-user upload rate limit; files stored write-once under random keys outside any web root; served only through an authorised endpoint with `nosniff` and a sandboxing CSP; checksum duplicate detection |
| Prompt injection | Verified (scenario 10) | Documents are data, never instructions; injection phrases flagged for review; AI output validated against a schema and treated as untrusted; no tool or SQL access from model output (AI_GUARDRAILS.md); e2e test with a malicious fixture |
| Financial controls | Verified | No payment execution; no bank details stored; human approval for POs and invoices; exports only after approval and mapping validation; exported only on a provider reference; idempotent export with reconciliation (scenario 9) |
| Audit | Verified | Append-only `audit_logs` enforced by a database trigger (also rejects TRUNCATE); sensitive keys redacted on write; readable in the app (Audit log page, record timelines) by permission |
| CSV export | Verified | Formula-injection defence on every CSV (`app/core/csvutil.py`); downloads audited |
| Error handling | Verified | Client-safe error envelope; no stack traces or database errors returned; request ID on every response and log line |
| Logging | Verified | Structured JSON logs; document text, prompts and secrets are not logged; `last_error_safe` fields hold safe messages only |
| Secrets | Verified | Only `.env.example` with placeholders in the repo; `.env`, keys and `backups/` gitignored; settings validation rejects placeholder secrets in staging and production |
| Dependencies | Checked 2026-12-03 | `pnpm audit` (prod and dev): no known vulnerabilities. Python: no audit tool installed (adding `pip-audit` is a new dependency; recommended for CI) |
| Backups | Tested locally | `make backup` / `make restore-check`: 42 tables restored row-for-row with append-only triggers present |
| Member and credential management | Verified | Invitation and reset links are one-time, single-use, stored as SHA-256 hashes, shown once (7 days for invitations, 24 hours for resets), and no e-mail is sent. Role and status changes cannot target yourself, only an owner manages owners, the last active owner is protected, and sessions are revoked on disable or role change; password reset ends all sessions and a password change ends other sessions. Audited (`member.*`, `auth.password_reset`, `auth.password_changed`); `integration/test_members.py` |
| Control settings | Verified | `PUT /organizations/current/settings` needs `org:manage` and a reason, validates ranges, and is audited with before and after values (`organization.settings_changed`) |
| Duplicate uploads | Fixed | A user without `documents:read` who uploads a file matching someone else's document gets 409 and learns nothing about it (`test_duplicate_upload_does_not_reveal_another_users_document`) |
| Supplier contact from exceptions | Verified | Template message (no AI) queued through the outbox to the mock e-mail provider, de-duplicated for 10 minutes, audited as `exception.supplier_contacted`; no message is delivered externally in this build |

## Data handled

Commercial and financial data: vendors (no bank details, no tax IDs in the MVP), POs, deliveries,
invoices and their documents, approvals and user names/emails. All data in this repository is
fictional.

| Data | Where | Protection |
|------|-------|------------|
| Uploaded documents | Object storage (local filesystem in development) | Private, write-once, served only via authorised endpoint; never modified by AI |
| Extracted text (`document_extractions.source_text`) | Database | Never logged; treat as confidential |
| Passwords | Database | argon2id hashes only |
| Session tokens | Cookie / database | Database stores SHA-256 hash only |
| Rate-limit keys | Database | SHA-256 hashes of email/IP; deleted after one day |
| AI provider traffic | OpenAI (only when `LLM_PROVIDER=openai`) | Rules extractor first; daily cap per org; one document per call, never mixed across tenants; no redaction of document text before sending (see gaps) |

## Production deployment requirements (not in this repository)

1. TLS everywhere; set `APP_ENV=production` (enables `Secure` cookies, HSTS, disables API docs).
2. Serve the SPA from a static host or CDN on the same site as the API, with at least:
   `Content-Security-Policy: default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`,
   plus the same `nosniff`, `Referrer-Policy` and `X-Frame-Options` headers as the API. Verify
   the document preview still renders before go-live.
3. Managed PostgreSQL 16 with encryption at rest, automated backups and point-in-time recovery; run
   the restore procedure on that environment and record the restore time.
4. Private, encrypted object storage with versioning (an S3 adapter is not implemented yet).
5. Secrets in a secret manager (`AUTH_SECRET_KEY`, `OPENAI_API_KEY`); rotate on staff changes.
6. Run the API with several workers only after confirming `RATE_LIMIT_STORE=database` (default).
7. Supervise the worker process (one or more; jobs use `SKIP LOCKED`), and alert on the Operations
   report's "oldest waiting job" and failures.
8. Restrict database roles: the application role should not be able to drop the append-only
   triggers; give read access to audit tables only to the roles that need it.

## Known gaps (accepted for the demo; resolve before or during a pilot)

Not implemented at all: real e-mail delivery (invitation and reset links are shared by the
administrator by hand), credit notes and void, e-mail intake, OCR for scanned documents, and
payment execution (out of scope by design).

| Gap | Risk | Recommendation |
|-----|------|----------------|
| No malware scanning of uploads | Malicious files stored (they are never executed or served inline as active content) | Add a scanning adapter (e.g. ClamAV) before accepting supplier email intake |
| No redaction before sending text to OpenAI | Supplier data leaves the platform when the paid tier is used | Customer decision in onboarding; keep `LLM_PROVIDER=mock` or rules-only until agreed |
| No retention or deletion tooling | Cannot honour contractual deletion on request | Implement per-organization retention and export before a paying pilot |
| Rate limiting covers sign-in and uploads only | Other expensive endpoints (reports, extraction requests) not limited | Add per-user limits at the reverse proxy |
| Python dependency audit not automated | Known CVEs could go unnoticed | Add `pip-audit` (needs approval as a new dev dependency) and Dependabot |
| No MFA or SSO | Password-only accounts (sign-in is rate-limited and passwords need 12 characters) | Add an identity provider (OIDC) for the pilot |
| Accessibility check is structural only | Colour contrast and screen-reader flows not audited automatically | Manual audit with a screen reader before pilot |
