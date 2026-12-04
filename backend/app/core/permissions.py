"""Roles and the explicit role → permission policy.

Rules:
- Authorization checks ask for a *permission*, never "is this user an admin".
- Permissions here grant access to *operations*. Financial approval authority
  (who may approve which amount) is decided by the approval policy engine
  (Phase 6), not by holding a role. Admin therefore has no approval permission.
- Project-scoped roles (project manager, site supervisor) additionally need a
  project assignment for project-specific records (enforced from Phase 2).
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    FINANCE_CONTROLLER = "finance_controller"
    AP_SPECIALIST = "ap_specialist"
    PROCUREMENT_MANAGER = "procurement_manager"
    PROJECT_MANAGER = "project_manager"
    SITE_SUPERVISOR = "site_supervisor"
    AUDITOR = "auditor"


class Permission(StrEnum):
    # Organization and membership
    ORG_READ = "org:read"
    ORG_MANAGE = "org:manage"
    MEMBERS_READ = "members:read"
    MEMBERS_MANAGE = "members:manage"
    AUDIT_READ = "audit:read"
    # Master data (Phase 2)
    PROJECTS_READ = "projects:read"
    PROJECTS_MANAGE = "projects:manage"
    PROJECTS_READ_ALL = "projects:read_all"  # bypasses project assignment for reads
    VENDORS_READ = "vendors:read"
    VENDORS_MANAGE = "vendors:manage"
    MATERIALS_READ = "materials:read"
    MATERIALS_MANAGE = "materials:manage"
    COST_CODES_READ = "cost_codes:read"
    COST_CODES_MANAGE = "cost_codes:manage"
    BUDGETS_READ = "budgets:read"
    BUDGETS_MANAGE = "budgets:manage"
    # Documents (Phase 3). Without DOCUMENTS_READ a user sees only their own uploads.
    DOCUMENTS_READ = "documents:read"
    DOCUMENTS_UPLOAD = "documents:upload"
    DOCUMENTS_REVIEW = "documents:review"
    # Purchase orders and receiving (Phase 4). APPROVE only makes a user *eligible*;
    # the approval policy decides whether they may approve a given PO.
    PURCHASE_ORDERS_READ = "purchase_orders:read"
    PURCHASE_ORDERS_MANAGE = "purchase_orders:manage"
    PURCHASE_ORDERS_APPROVE = "purchase_orders:approve"
    RECEIVING_READ = "receiving:read"
    RECEIVING_CREATE = "receiving:create"
    RECEIVING_OVERRIDE = "receiving:override"  # accept more than ordered, with a reason
    RECEIVING_REVERSE = "receiving:reverse"
    # Invoices and exceptions (Phase 5)
    INVOICES_READ = "invoices:read"
    INVOICES_MANAGE = "invoices:manage"  # create, correct, re-match, reject
    EXCEPTIONS_READ = "exceptions:read"
    EXCEPTIONS_RESOLVE = "exceptions:resolve"  # non-financial resolutions
    # Changes financial facts (accept a variance, override a duplicate flag, non-PO route).
    EXCEPTIONS_ACCEPT_FINANCIAL = "exceptions:accept_financial"
    # Approvals (Phase 6). DECIDE makes a user eligible; the policy decides per request.
    APPROVALS_READ = "approvals:read"
    APPROVALS_DECIDE = "approvals:decide"
    APPROVALS_REASSIGN = "approvals:reassign"
    APPROVAL_POLICIES_MANAGE = "approval_policies:manage"
    # Requisitions and sourcing (Phase 7)
    REQUISITIONS_READ = "requisitions:read"
    REQUISITIONS_CREATE = "requisitions:create"
    REQUISITIONS_REVIEW = "requisitions:review"  # request information, cancel others' requests
    SOURCING_MANAGE = "sourcing:manage"  # RFQs, quotations, selection, convert to PO
    # Accounting (Phase 8)
    ACCOUNTING_READ = "accounting:read"
    ACCOUNTING_EXPORT = "accounting:export"  # prepare / export approved invoices
    ACCOUNTING_MAPPINGS_MANAGE = "accounting:mappings_manage"
    # Reporting (Phase 9). Project-scoped roles see their projects only.
    REPORTS_READ = "reports:read"


P = Permission

_READ_MASTER_DATA = frozenset(
    {P.PROJECTS_READ, P.VENDORS_READ, P.MATERIALS_READ, P.COST_CODES_READ, P.BUDGETS_READ}
)

_DOCS_FULL = frozenset({P.DOCUMENTS_READ, P.DOCUMENTS_UPLOAD, P.DOCUMENTS_REVIEW})
_PO_READ = frozenset({P.PURCHASE_ORDERS_READ, P.RECEIVING_READ})
_AP_WORK = frozenset(
    {
        P.INVOICES_READ,
        P.INVOICES_MANAGE,
        P.EXCEPTIONS_READ,
        P.EXCEPTIONS_RESOLVE,
        P.ACCOUNTING_READ,
        P.ACCOUNTING_EXPORT,
    }
)
# Admin configures the system but holds no financial decision authority (CLAUDE.md §5.7).
_ADMIN = frozenset(Permission) - {
    P.EXCEPTIONS_ACCEPT_FINANCIAL,
    P.APPROVALS_DECIDE,
    P.PURCHASE_ORDERS_APPROVE,
}
_APPROVER = frozenset({P.APPROVALS_READ, P.APPROVALS_DECIDE})

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.OWNER: frozenset(Permission),
    Role.ADMIN: _ADMIN,
    Role.FINANCE_CONTROLLER: _READ_MASTER_DATA
    | _DOCS_FULL
    | _PO_READ
    | _AP_WORK
    | _APPROVER
    | {
        P.REQUISITIONS_READ,
        P.ACCOUNTING_MAPPINGS_MANAGE,
        P.APPROVALS_REASSIGN,
        P.EXCEPTIONS_ACCEPT_FINANCIAL,
        P.PURCHASE_ORDERS_APPROVE,
        P.RECEIVING_OVERRIDE,
        P.RECEIVING_REVERSE,
        P.ORG_READ,
        P.MEMBERS_READ,
        P.AUDIT_READ,
        P.PROJECTS_READ_ALL,
        P.VENDORS_MANAGE,
        P.COST_CODES_MANAGE,
        P.BUDGETS_MANAGE,
        P.REPORTS_READ,
    },
    Role.AP_SPECIALIST: _READ_MASTER_DATA
    | _DOCS_FULL
    | _PO_READ
    | _AP_WORK
    | {P.ORG_READ, P.PROJECTS_READ_ALL, P.APPROVALS_READ, P.REQUISITIONS_READ, P.REPORTS_READ},
    Role.PROCUREMENT_MANAGER: _READ_MASTER_DATA
    | {
        P.ORG_READ,
        P.PROJECTS_READ_ALL,
        P.VENDORS_MANAGE,
        P.MATERIALS_MANAGE,
        P.DOCUMENTS_READ,
        P.DOCUMENTS_UPLOAD,
        P.PURCHASE_ORDERS_MANAGE,
        P.PURCHASE_ORDERS_APPROVE,
        P.RECEIVING_CREATE,
        P.RECEIVING_OVERRIDE,
        P.RECEIVING_REVERSE,
        P.INVOICES_READ,
        P.EXCEPTIONS_READ,
        P.EXCEPTIONS_RESOLVE,
        P.REQUISITIONS_READ,
        P.REQUISITIONS_CREATE,
        P.REQUISITIONS_REVIEW,
        P.SOURCING_MANAGE,
        P.REPORTS_READ,
    }
    | _PO_READ
    | _APPROVER,
    Role.PROJECT_MANAGER: _READ_MASTER_DATA
    | _PO_READ
    | {
        P.ORG_READ,
        P.DOCUMENTS_UPLOAD,
        P.PURCHASE_ORDERS_APPROVE,
        P.RECEIVING_CREATE,
        P.INVOICES_READ,
        P.EXCEPTIONS_READ,
        P.REQUISITIONS_READ,
        P.REQUISITIONS_CREATE,
        P.REPORTS_READ,
    }
    | _APPROVER,
    Role.SITE_SUPERVISOR: frozenset(
        {
            P.ORG_READ,
            P.PROJECTS_READ,
            P.MATERIALS_READ,
            P.DOCUMENTS_UPLOAD,
            P.RECEIVING_CREATE,
            P.REQUISITIONS_READ,
            P.REQUISITIONS_CREATE,
        }
    )
    | _PO_READ,
    Role.AUDITOR: _READ_MASTER_DATA
    | _PO_READ
    | {
        P.ORG_READ,
        P.MEMBERS_READ,
        P.AUDIT_READ,
        P.PROJECTS_READ_ALL,
        P.DOCUMENTS_READ,
        P.INVOICES_READ,
        P.EXCEPTIONS_READ,
        P.APPROVALS_READ,
        P.REQUISITIONS_READ,
        P.ACCOUNTING_READ,
        P.REPORTS_READ,
    },
}

# Roles that may appear as approvers in a policy step.
DECISION_ROLES = frozenset(
    r for r, perms in ROLE_PERMISSIONS.items() if P.APPROVALS_DECIDE in perms
)

# Roles carrying financial decision authority. Only an owner may grant them, change them or
# manage members who hold them (TRIAGE decision 1, D-67): an administrator must not be able to
# mint an approver identity it controls.
FINANCIAL_AUTHORITY_PERMISSIONS = frozenset(
    {P.APPROVALS_DECIDE, P.EXCEPTIONS_ACCEPT_FINANCIAL, P.PURCHASE_ORDERS_APPROVE}
)
APPROVAL_AUTHORITY_ROLES = frozenset(
    r for r, perms in ROLE_PERMISSIONS.items() if perms & FINANCIAL_AUTHORITY_PERMISSIONS
)

# Roles whose project-specific access depends on explicit project assignment.
PROJECT_SCOPED_ROLES = frozenset({Role.PROJECT_MANAGER, Role.SITE_SUPERVISOR})


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
