# Architecture

> Status: **Proposed** (Phase 0). No application code exists yet.
> Decisions referenced as `D-xx` are recorded in `ASSUMPTIONS_AND_DECISIONS.md`.

## 1. Current-state assessment (2026-12-03)

| Area                | Finding                                                                 |
|---------------------|-------------------------------------------------------------------------|
| Repository contents | `CLAUDE.md` (spec), `Construction_Procurement_Invoice_Automation_Overview.docx` (concept doc). No source code. |
| Version control     | **Not a git repository.** No history, no `.gitignore`.                  |
| Backend / frontend  | None.                                                                   |
| Database / migrations | None.                                                                 |
| Auth / RBAC         | None.                                                                   |
| Tests / CI          | None.                                                                   |
| Docker / local dev  | None in repo.                                                           |
| Secrets exposure    | None found (no `.env`, keys, or credentials in the workspace).          |

**Reusable code:** none. This is a greenfield build. The stack in `CLAUDE.md` §3.1
is adopted as-is, since no existing equivalent exists to preserve.

### Local toolchain detected

| Tool            | Version          | Note                                                         |
|-----------------|------------------|--------------------------------------------------------------|
| Python          | 3.12.1, 3.13.11  | 3.12 satisfies the spec. Target 3.12.                        |
| uv              | 0.13.7           | Proposed Python package/venv manager (D-04).                 |
| Node / pnpm     | 26.12 / 10.8.1   | Frontend toolchain (D-05).                                   |
| Docker / Compose| 29.1.3 / v5.0.0  | **Daemon not running** at time of check; start Docker Desktop. |
| PostgreSQL (Homebrew) | **14.20**  | **Below spec (16+).** Use Postgres 16 via Docker Compose (D-03). |
| Redis           | 8.6.1            | Not required for MVP (D-07).                                 |
| git / gh        | 2.54 / 2.103     | Available; repo needs `git init`.                            |

## 2. Target system context

```text
             ┌──────────────────────── Browser (React SPA) ─────────────────────────┐
             │ Dashboard · Invoices · Exceptions · Approvals · POs · Deliveries ... │
             └───────────────┬───────────────────────────────────────────────────────┘
                             │ HTTPS, /api/v1, HttpOnly session cookie + CSRF token
             ┌───────────────▼───────────────────────────────────────────────────────┐
             │ FastAPI app (stateless)                                               │
             │  routers → services (txn boundary) → repositories (tenant-scoped)     │
             │  policies (RBAC, state machines, approval engine, matching engine)    │
             │  writes: business rows + audit_logs + outbox/jobs  (one transaction)  │
             └──────┬──────────────────────┬──────────────────────┬──────────────────┘
                    │                      │                      │
             ┌──────▼──────┐      ┌────────▼────────┐    ┌────────▼─────────┐
             │ PostgreSQL  │◄─────┤ Worker process  │    │ Object storage   │
             │ 16          │ jobs │ (same codebase) │───►│ local FS (dev) / │
             │             │      │                 │    │ S3-compatible    │
             └─────────────┘      └───────┬─────────┘    └──────────────────┘
                                          │ adapters (timeouts, retries, idempotency)
                   ┌──────────────────────┼─────────────────────────┐
              OCRProvider          LLMProvider              AccountingProvider / EmailProvider
              (mock | real)        (mock | OpenAI)          (mock | CSV | QuickBooks sandbox later)
```

No LLM or external call is ever made while a database transaction is open
(`CLAUDE.md` §10.1). The API enqueues a job, and the worker calls the provider and then
persists the result in a fresh transaction.

## 3. Repository layout (proposed)

```text
/
  CLAUDE.md
  README.md                    setup + run instructions
  docker-compose.yml           postgres:16 (+ minio later)
  .env.example                 placeholders only
  .gitignore
  Makefile                     dev, test, lint, migrate, seed shortcuts
  docs/                        see CLAUDE.md §17
  backend/
    pyproject.toml             uv-managed
    alembic.ini
    alembic/versions/
    app/
      main.py
      core/        config, database, security, permissions, logging, errors, idempotency, tenancy
      modules/<domain>/  router.py service.py repository.py models.py schemas.py policies.py
      ai/          providers/ prompts/ schemas/ extraction/ ...
      integrations/ accounting/ email/ storage/ ocr/   (adapter interfaces + mock impls)
      workers/     job runner + handlers
      seed/        idempotent demo seed
    tests/
      unit/ integration/ e2e/
  frontend/
    package.json               pnpm
    src/ app/ components/ features/<area>/ lib/{api,auth,validation,formatting}/ types/
```

Domain modules are added only in the phase that needs them. Empty placeholder
modules are not created.

## 4. Backend layering rules

| Layer        | Responsibility                                     | May not                                  |
|--------------|----------------------------------------------------|------------------------------------------|
| Router       | HTTP, auth dependency, request/response schemas    | Contain business rules or raw queries    |
| Service      | Use-case orchestration, **owns the transaction**, emits audit + jobs | Call HTTP providers inside a txn |
| Repository   | Queries. **Every method takes `OrgContext`.**     | Run an unscoped query on tenant tables   |
| Policies     | RBAC checks, state-machine transitions, business rules (pure functions where possible) | Touch the DB directly |
| Models       | SQLAlchemy 2.x typed mappings                      | -                                        |
| Schemas      | Pydantic v2 I/O, Decimal-as-string for money       | Use `float` for money or quantity        |

## 5. Cross-cutting design

### 5.1 Tenancy (defense in layers)
1. **Request:** session → user → active `organization_membership` resolves `OrgContext(org_id, user_id, role, project_ids)`. Org IDs supplied by the client are never trusted without a membership check.
2. **Repository:** a base `TenantRepository` that injects `WHERE organization_id = :org` and refuses to run without a context.
3. **Schema:** tenant tables carry `organization_id`. Child-to-parent FKs are **composite** `(organization_id, parent_id) → parent(organization_id, id)`, so the database itself rejects a cross-tenant reference (for example, an invoice in org A pointing at a PO in org B).
4. **Postgres RLS:** planned as defense in depth (Phase 10, or earlier if cheap). It does not replace the application checks.
5. **Cross-tenant reads return 404**, not 403, so the response does not reveal that the record exists.

### 5.2 Authorization
Fixed `Role` enum and an explicit `Permission` enum. A single `ROLE_PERMISSIONS`
map (code, unit-tested as a matrix) defines what each role can do. Project-scoped
roles (PM, site supervisor) additionally require project assignment. Financial
approval authority comes from the **approval policy engine**, not from role alone.
For example, Admin does not imply approve-everything.

### 5.3 Money and quantities
- DB: `NUMERIC(18,2)` for amounts, `NUMERIC(18,4)` for unit prices and quantities (D-09).
- Python: `decimal.Decimal` only, with a shared `money.py` (quantize, `ROUND_HALF_UP`, currency check).
- API: decimals serialized as strings. Floats are rejected on input.
- Currency: ISO 4217 code on each monetary record. Mixed-currency arithmetic raises an error.

### 5.4 Audit
`audit_logs` is append-only. Rows are written **in the same transaction** as the change.
A DB trigger rejects `UPDATE`/`DELETE`, and the app DB role has those privileges revoked.
`before_json`/`after_json` pass through a redactor that strips tax IDs, tokens, and secrets.

### 5.5 Background work and workflow state (D-07)
A Postgres-backed job table (`SELECT … FOR UPDATE SKIP LOCKED`) runs in a worker
process from the same codebase. The job table doubles as a transactional **outbox**:
a business change and its follow-up job commit atomically. Jobs carry `organization_id`
and an idempotency key, and the worker re-validates org context. Workflow status
lives on the entity (state machine) and in `workflow_instances/events`. No Redis,
Celery, or Temporal for the MVP. Revisit if throughput or long-running orchestration
needs it.

### 5.6 Idempotency
An `Idempotency-Key` header on retryable POSTs (create, submit, export, send) is stored
in `idempotency_keys(org_id, key, request_hash, response)`. Exports also use
a deterministic provider-side key (for example, `invoice:{id}:v{revision}`) and
reconcile with the provider before any retry.

### 5.7 Documents and AI
- Upload: content-type sniffing (magic bytes) plus an allowlist (PDF/JPEG/PNG), a size limit, and a SHA-256 checksum. Files are stored under a non-guessable key and never in a public bucket. Downloads go through short-lived signed URLs or an authenticated proxy.
- Source bytes are immutable. Each extraction is a new `document_extractions` row.
- Extraction: provider output → versioned Pydantic schema → deterministic validators (totals reconcile, dates parse, currency known) → per-field confidence thresholds → `needs_review` or proceed.
- Prompts keep system instructions separate from document text. Document text is delimited and labelled as untrusted data. No tool calls from the model in the extraction path.
- A `mock` LLM/OCR provider is the default so the system and tests run without credentials.

### 5.8 Observability
Structured JSON logs carry `request_id`, `org_id`, `actor_id`, entity, provider, duration,
outcome, and a safe error code. Invoice text is never logged. Errors return a stable
envelope `{error: {code, message, request_id, details?}}` with no stack traces.

## 6. Frontend (D-05)
React + TypeScript SPA (Vite), React Router, TanStack Query, Tailwind, an
accessible headless component library (Radix-based), Zod forms. The API client sends
the CSRF header and handles the error envelope. Permission-aware UI only hides or
disables actions; the server remains authoritative. Navigation items appear only
for implemented features.

## 7. Testing approach
- **Unit:** money, state machines, matching, approval policy, permission matrix (pure functions).
- **Integration:** pytest against a real Postgres 16 (Compose service), with each test inside a rolled-back transaction or a per-run schema. Alembic migrations run from empty in CI.
- **Tenant isolation suite:** for each endpoint, a parametrized test proves that org A cannot read or write org B.
- **E2E:** the 10 scenarios in `CLAUDE.md` §11.3, first as API-level tests and later through Playwright for UI.
- **CI:** GitHub Actions (lint, typecheck, migrate, test) once the repo is under git with a remote.
