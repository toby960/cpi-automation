# Administrator Guide

For the owner or administrator of an organization, and whoever runs the system. This is a demo
build for a fictional contractor. Where something cannot be done in the application today, this
guide says so. Phase 10 (hardening and pilot readiness) work has landed (security pass, tenant
review, load test, backup and restore test, accessibility checks), but this is still a demo build;
repeat the checks in your own environment before any pilot.

## 1. Local setup

Prerequisites: Docker Desktop (running), [uv](https://docs.astral.sh/uv/), Node 20+, pnpm 10, `make`.

```bash
cp .env.example .env      # placeholders only
make db-up                # Postgres 16 on localhost:5433
make install              # backend (uv sync) and frontend (pnpm install)
make migrate              # apply migrations
make seed                 # fictional demo org and data; safe to rerun
make api                  # API on http://localhost:8000
make worker               # separate terminal: background jobs
make web                  # separate terminal: app on http://localhost:5173
```

API docs (OpenAPI): `http://localhost:8000/api/v1/docs`.

Other commands:

| Command | Purpose |
|---------|---------|
| `make help` | List commands |
| `make db-down` | Stop Postgres (data volume is kept) |
| `make remind` | Run the approval reminder and escalation sweep now |
| `make test`, `make test-unit`, `make check` | Backend tests, tests without a database, everything CI runs |
| `make e2e` | Browser tests on a separate, recreated `construction_ops_e2e` database (API on 8010, web on 5180). It does not touch the development database. |
| `make backup` | Dump the dev database and archive local documents into the gitignored `backups/` folder, with SHA256SUMS |
| `make restore-check` | Restore the newest dump into `construction_ops_restore_check` and verify row counts and the append-only triggers |

`make seed` refuses to run unless `APP_ENV` is `development` or `test`.

Demo accounts are listed in [DEMO_GUIDE.md](DEMO_GUIDE.md). The demo password comes from
`SEED_DEMO_PASSWORD` if set, otherwise a documented fictional default. Never reuse it anywhere real.

## 2. Environment variables

Configuration is read from the environment and `.env` at the repository root. Never commit `.env`.
`.env.example` contains placeholders only. Defaults below are from `backend/app/core/config.py`.

| Variable | Purpose | Default if unset |
|----------|---------|------------------|
| `APP_ENV` | `development`, `test`, `staging`, `production` | `development` |
| `APP_NAME`, `API_BASE_URL`, `FRONTEND_URL`, `LOG_LEVEL` | Naming, URLs, logging | see config |
| `DATABASE_URL` | PostgreSQL URL (required; must start with `postgresql`) | none |
| `TEST_DATABASE_URL` | Separate test database used by tests | see `.env.example` |
| `AUTH_SECRET_KEY` | Session signing secret. **In staging or production it must be a random value of at least 32 characters, or the app will not start.** | placeholder (development only) |
| `SESSION_EXPIRE_MINUTES` | Session lifetime | 480 |
| `LLM_PROVIDER` | `mock` or `openai` | `mock` |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | Required when `LLM_PROVIDER=openai` (startup fails without both) | empty |
| `OPENAI_TIMEOUT_SECONDS` | Provider call timeout | 60 |
| `AI_DAILY_CALL_LIMIT_PER_ORG` | Paid AI extractions per organization per UTC day | 25 |
| `OPENAI_IMAGE_EXTRACTION` | Allow vision (image) extraction | false |
| `OCR_PROVIDER` | Only `mock` exists (scanned documents go to manual review) | `mock` |
| `ACCOUNTING_PROVIDER` | Default for new organizations: `mock` or `csv` | `mock` |
| `OBJECT_STORAGE_PROVIDER`, `OBJECT_STORAGE_LOCAL_PATH` | Only `local` exists; relative paths resolve from the repo root | `local`, `storage` |
| `OBJECT_STORAGE_BUCKET/ENDPOINT/ACCESS_KEY/SECRET_KEY` | Placeholders for a future S3-compatible provider; not used today | empty |
| `EMAIL_PROVIDER`, `EMAIL_FROM` | Email is mock-only today (records, does not send) | `mock` |
| `QUICKBOOKS_*` | Placeholders; QuickBooks is not implemented | empty |
| `DOCUMENT_MAX_UPLOAD_MB` | Upload size limit | 25 (max 200) |
| `DOCUMENT_UPLOADS_PER_10_MIN` | Upload rate limit | 60 |
| `AI_EXTRACTION_MAX_RETRIES` | Retries for transient extraction failures | 3 |
| `EXTRACTION_MAX_TEXT_CHARS` | Limit on text read from a document | 60000 |
| `WORKER_POLL_SECONDS` | Worker polling interval | 2.0 |
| `RATE_LIMIT_STORE` | `database` (shared across API processes) or `memory`. Applies to login lockout and upload limits. | `database` |

Security behavior: all API responses carry security headers; in staging and production HSTS is added and `/docs` is not served. Login locks out after 5 failures per email or 20 per IP in 15 minutes (keys are hashed).

Secrets (`AUTH_SECRET_KEY`, `OPENAI_API_KEY`) are never shown in logs or the UI. Do not paste them
into tickets or chat.

## 3. Members and roles

The **Members** page lists name, email, role, and status. Owners and administrators manage people:

- **Invite a person** (**New member email**, **New member full name**, **New member role**, **Create
  invitation**) shows a one-time link with **Copy link**. **No e-mail is sent**; you must share the
  link yourself. The person opens `/accept-invite` and chooses a password (at least 12 characters),
  or, if the email already has an account, enters that account's current password.
- Per row: a **Role** select, **Disable** / **Re-enable**, **Password reset link** (active members;
  owners only, and only for people who belong to no other organization), and **New invitation link**
  (invited members). Reset links open `/reset-password`.
- Links expire (invitation 7 days, reset 24 hours), work once, and are stored hashed.
- Rules: nobody changes their own role or status; only owners grant or manage roles with approval
  authority (owner, finance controller, procurement manager, project manager), administrators manage
  admin, AP specialist, site supervisor and auditor; every role grant notifies the other owners in-app;
  the last active owner is protected; disabling someone or changing their role ends their sessions.
- A user can belong to more than one organization (a switcher appears in the header). Any signed-in
  user can open **Account** to change their password or create a new organization (the creator
  becomes owner and default approval policies are installed). `ALLOW_ORGANIZATION_SIGNUP` turns
  organization creation on or off (unset: on in development, off in staging/production); a person can
  own at most `MAX_OWNED_ORGANIZATIONS` (default 5).

Because mail is mock-only, links and messages must be shared manually until a real provider exists.

**Project assignment** is separate from role. On a project's page, **Assigned team** and **Assign
member** control which projects a Project Manager or Site Supervisor can see. Without assignment
they see nothing for that project. Other roles see all projects.

### Role to capability summary

The full generated matrix is in [PERMISSIONS.md](PERMISSIONS.md). Short summary derived from `backend/app/core/permissions.py`. "Eligible to decide" means the role may be named in
an approval policy; the policy and separation of duties still decide per request.

| Role | Can do | Cannot do |
|------|--------|-----------|
| Owner | Everything, including approving (eligible to decide), accepting financial exceptions, policies, mappings | Cannot bypass audit logging or the policy engine; cannot decide twice on one request or approve what they created or edited |
| Administrator | Everything except the three items at right: members, projects, vendors, materials, cost codes, budgets, documents, POs, receiving, invoices, exceptions (operational), approval policies, reassigning approval steps, accounting export and mappings, reports | **No approval authority**: cannot decide approvals, cannot approve POs, cannot accept financial exceptions (variances, not-a-duplicate, non-PO) |
| Finance Controller | Read master data; manage vendors, cost codes, budgets; documents (read, upload, review); invoices (manage); exceptions (resolve, accept financial); approvals (decide, reassign); accounting (export, manage mappings); override receiving and reverse deliveries; reports; members and audit read | Create or edit POs, create requisitions, record deliveries, edit approval policies |
| AP Specialist | Documents (read, upload, review); invoices (manage); exceptions (resolve operational); accounting (read, export); read POs, deliveries, requisitions, approvals; reports | Approve anything; accept financial exceptions; manage mappings or policies; create POs |
| Procurement Manager | Vendors and materials (manage); POs (manage); record, override, and reverse deliveries; requisitions (create, review); sourcing (RFQs, quotes, selection, convert to PO); resolve operational exceptions; read invoices; reports; eligible to decide approvals | Review documents, manage invoices, export, edit policies |
| Project Manager | Read assigned projects; create requisitions; record deliveries; upload documents; read invoices and exceptions; reports on their projects; eligible to decide approvals on their projects | Edit anything else; see other projects |
| Site Supervisor | Read assigned projects and materials; create requisitions; record deliveries; upload documents; read POs and deliveries | Vendors, invoices, approvals, reports |
| Auditor | Read-only on records, documents, invoices, exceptions, approvals, accounting, reports, members | Any change |

## 4. Approval policies

Open **Approval policies** (visible to anyone with approvals access; only Owner and Administrator
get **Edit**).

- A policy has a priority (lowest number is checked first), an amount range (**From amount
  (inclusive)**, **Up to (exclusive, blank = no limit)**), and approval slots. Each slot names roles
  that may approve (any of Owner, Finance Controller, Procurement Manager, Project Manager) and
  optionally **PM must be on the project**.
- Slots with the same step number run in parallel and all must approve. Lower step numbers go first.
- **Save new version** creates version N+1. Requests already in progress keep the version they
  started with. Every change is audited.
- Administrators, AP specialists, auditors, and site staff cannot be named as approvers (the server
  refuses).

Default demo policies (installed automatically; roles shown are who may decide):

| Document | Amount | Steps |
|----------|--------|-------|
| PO and invoice | below $1,000 | Procurement manager, project manager, or owner (project-scoped) |
| PO and invoice | $1,000 to $4,999.99 | Project manager or owner (project-scoped) |
| PO and invoice | $5,000 to $14,999.99 | Step 1 project manager or owner; step 2 finance controller or owner |
| PO and invoice | $15,000 and above | Owner |
| Invoice without a PO | below $15,000 | Finance controller or owner |
| Invoice without a PO | $15,000 and above | Step 1 finance controller; step 2 owner |
| Requisition | any | Project manager, procurement manager, or owner (project-scoped) |

These follow the demo table in the product spec and are not a recommendation for a real customer.

**Separation of duties (always on):** the person who requested or created an item, or edited an
invoice's data, cannot approve it. Nobody can decide twice on the same request. Administrator has
no approval permission at all.

**Managing policies:** the page has a group each for Purchase orders, Invoices, and Requisitions.
Each group has **New policy**, and each policy has **Edit** and **Deactivate**. Editor fields:
**Name**, **Priority (lower is checked first)**, **Hours to decide each step**, **From amount
(inclusive)**, **Up to (exclusive, blank = no limit)**, **Applies to** (invoices: PO or non-PO),
**Vendor** (any, approved, unapproved; an unknown vendor counts as not approved), and per slot
**Approvals needed** (distinct people), roles, and **PM must be on the project**. Overdue items
trigger reminders (section 8). Policies for project-specific conditions exist in the engine and API
but are not in the editor.

## 5. Accounting connection and mappings

Open **Accounting**.

- **Connection** shows the export method and status. Users with mapping permission (Owner, Admin,
  Finance Controller) can switch **Export method** between **Mock push (demo)** and **CSV + manual
  confirmation**. The mock provider is an in-database stand-in, not a real ledger.
- **Mappings:** each vendor needs an accounting vendor ID, and each cost code a GL account. Export
  is blocked for an invoice until the mappings it needs exist. The demo seed maps everything except
  cost code 31-000 (Earthwork), on purpose.
- **Export history** shows each attempt, status, attempts, accounting reference, and last error.
- Export is idempotent (one sync event per invoice) and retries reconcile with the provider before
  creating again. See [INTEGRATIONS.md](INTEGRATIONS.md).
- QuickBooks Online, Procore, and Sage are not implemented. No credentials are stored. No payment is
  ever initiated.

## 6. Matching and receiving tolerances

Defaults (from the code): unit price may exceed the PO price by **2%** (or an absolute amount per
unit, default 0); billed quantity tolerance **0%** over accepted; rounding tolerance **$0.01**;
over-receipt tolerance **0%**.

Owners and administrators change these on **Organization settings** (everyone else sees it
read-only). Organization details: **Name**, **Legal name**, **Timezone (IANA)** (**Save details**).
**Control settings (tolerances)**, saved with **Save settings** and a required **Reason for the
change**:

| Setting | Default |
|---------|---------|
| Unit price tolerance (%) | 2 |
| Unit price tolerance (amount) | 0 |
| Quantity tolerance (%) | 0 |
| Invoice total rounding tolerance | 0.01 |
| Over-receipt tolerance (%) | 0 |
| Extraction confidence threshold (0.5 to 1) | 0.9 |
| Extraction arithmetic tolerance | 0.01 |

Each change is audited (`organization.settings_changed`, with before and after values). The page
shows the current matching policy version. Each stored match records the policy version it used, so
older matches stay reproducible. Values are stored in the organization's `settings_json`.

## 7. AI settings

- `LLM_PROVIDER=mock` (default): deterministic offline reader for fictional demo documents. No
  credentials, no network, no cost.
- `LLM_PROVIDER=openai`: needs `OPENAI_API_KEY` and `OPENAI_MODEL`. Use only fictional or
  customer-approved documents, and check the provider's data-retention terms first.
- AI is the **last** step: the free rules extractor runs first. A paid call happens only when rules
  leave review reasons an AI could fix, the document is not flagged for suspicious instructions, and
  the organization is under `AI_DAILY_CALL_LIMIT_PER_ORG` (default 25 per UTC day). Over the cap, the
  document goes to manual review.
- `OPENAI_IMAGE_EXTRACTION` (default false): when false, images and scanned PDFs without a text layer
  go to manual review. Vision calls cost more, so enable deliberately.
- AI output is validated against a fixed schema and checked with deterministic arithmetic. It never
  approves, pays, changes status, or sees other organizations' data.
- Usage (calls and tokens) appears on **Reports** > **Processing & AI**. No currency estimate is
  shown.

Details: [AI_GUARDRAILS.md](AI_GUARDRAILS.md).

## 8. The worker and reminders

`make worker` runs the background worker. It processes document extraction, notification email
records, and accounting exports. **If it is not running, uploaded documents stay queued and exports
do not complete.** Failed jobs are recorded and retried with backoff for transient errors.

Every 15 minutes the worker also runs the approval sweep: it notifies eligible approvers of overdue
approval steps and, after 48 hours overdue, notifies owners and finance controllers. Each reminder
is sent once per day per step. `make remind` runs the sweep immediately.

**Reports** > **Operations** (organization-wide roles) shows jobs by type and status, the oldest waiting job (if that keeps growing, the worker is not running), stuck jobs, recent failures with safe error messages, failed documents, unconfirmed exports, and past-due approvals.

Notifications are in-app (the **Notifications** menu) plus mock email records. No real email is sent.

## 9. Audit log access

Important actions are written to an append-only audit table (a database trigger rejects update and
delete, and the application role has those privileges revoked). Entries record who, what, when, and
before/after values with sensitive data redacted. They include approvals, exceptions, matching,
exports, policy changes, mapping changes, deliveries, and corrections.

Owner, administrator, finance controller, and auditor see an **Audit log** menu item
(`/audit-log`; API `GET /audit-logs`): newest first, filters **Action starts with** and **Record
type**, expandable **Details** with redacted before/after values. Every invoice and PO page has an
**Audit timeline** card (API `/invoices/{id}/timeline`, `/purchase-orders/{id}/timeline`) visible to
anyone who can read the record. There is no export of the log yet.

## 10. Data retention and deletion

What exists:

- Business records are not deleted by the application. Rejections, cancellations, and reversals
  keep the original on record.
- Original uploaded files are stored in the configured private storage (a local `storage`
  directory in development) and are never overwritten. Extraction revisions are stored separately.
- Audit entries cannot be changed or removed through the application.
- Uploaded documents are served only to authorized users of the owning organization.

What does not exist:

- No retention schedule, automatic purge, or customer-initiated data export or deletion feature.
- No document delete endpoint.
- Backup and restore are scripted for the local setup (`make backup`, `make restore-check`; tested locally). Production should use managed, encrypted backups; repeat the restore test there.
- No malware scanning of uploads. Uploads are checked for allowed type (by file content signature) and size only.

For a demo environment, the way to start over is to recreate the separate demo database; see
[DEMO_GUIDE.md](DEMO_GUIDE.md). Do not put real invoices, customer data, or personal information in
the demo or the repository.

## 11. Known gaps for administrators

- AI limits (daily cap, image extraction) are environment settings only; tolerances are on Organization settings.
- Mock email and mock accounting only; no supplier portal.
- Phase 10 checks were run in a development setup only; repeat them for any real deployment.
- No real e-mail delivery (invitation links and supplier messages must be shared manually), no PO PDF or dispatch, no e-mail intake of invoices.
- No credit notes or void, no OCR, no retention tooling, local file storage only, QuickBooks not built.
