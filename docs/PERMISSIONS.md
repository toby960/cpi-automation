# Permission matrix

Generated from `backend/app/core/permissions.py` by `python -m app.core.permissions_doc`.
Do not edit by hand: `tests/unit/test_permissions_doc.py` fails if this file is out of date.

The server enforces every permission on every request; the UI only hides what a role
cannot do. Project-scoped roles (project_manager, site_supervisor) see only projects they are assigned to or manage.
Admin configures the system but cannot decide approvals or accept financial variances (§5.7).


| Permission | Owner | Admin | Finance | AP | Procure | PM | Site | Auditor |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| `org:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `org:manage` | ✓ | ✓ |  |  |  |  |  |  |
| `members:read` | ✓ | ✓ | ✓ |  |  |  |  | ✓ |
| `members:manage` | ✓ | ✓ |  |  |  |  |  |  |
| `audit:read` | ✓ | ✓ | ✓ |  |  |  |  | ✓ |
| `projects:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `projects:manage` | ✓ | ✓ |  |  |  |  |  |  |
| `projects:read_all` | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |
| `vendors:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| `vendors:manage` | ✓ | ✓ | ✓ |  | ✓ |  |  |  |
| `materials:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `materials:manage` | ✓ | ✓ |  |  | ✓ |  |  |  |
| `cost_codes:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| `cost_codes:manage` | ✓ | ✓ | ✓ |  |  |  |  |  |
| `budgets:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| `budgets:manage` | ✓ | ✓ | ✓ |  |  |  |  |  |
| `documents:read` | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |
| `documents:upload` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| `documents:review` | ✓ | ✓ | ✓ | ✓ |  |  |  |  |
| `purchase_orders:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `purchase_orders:manage` | ✓ | ✓ |  |  | ✓ |  |  |  |
| `purchase_orders:approve` | ✓ |  | ✓ |  | ✓ | ✓ |  |  |
| `receiving:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `receiving:create` | ✓ | ✓ |  |  | ✓ | ✓ | ✓ |  |
| `receiving:override` | ✓ | ✓ | ✓ |  | ✓ |  |  |  |
| `receiving:reverse` | ✓ | ✓ | ✓ |  | ✓ |  |  |  |
| `invoices:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| `invoices:manage` | ✓ | ✓ | ✓ | ✓ |  |  |  |  |
| `exceptions:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| `exceptions:resolve` | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |
| `exceptions:accept_financial` | ✓ |  | ✓ |  |  |  |  |  |
| `approvals:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| `approvals:decide` | ✓ |  | ✓ |  | ✓ | ✓ |  |  |
| `approvals:reassign` | ✓ | ✓ | ✓ |  |  |  |  |  |
| `approval_policies:manage` | ✓ | ✓ |  |  |  |  |  |  |
| `requisitions:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `requisitions:create` | ✓ | ✓ |  |  | ✓ | ✓ | ✓ |  |
| `requisitions:review` | ✓ | ✓ |  |  | ✓ |  |  |  |
| `sourcing:manage` | ✓ | ✓ |  |  | ✓ |  |  |  |
| `accounting:read` | ✓ | ✓ | ✓ | ✓ |  |  |  | ✓ |
| `accounting:export` | ✓ | ✓ | ✓ | ✓ |  |  |  |  |
| `accounting:mappings_manage` | ✓ | ✓ | ✓ |  |  |  |  |  |
| `reports:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |
