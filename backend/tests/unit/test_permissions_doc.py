from pathlib import Path

from app.core.permissions import ROLE_PERMISSIONS, Permission, Role
from app.core.permissions_doc import render

DOC = Path(__file__).resolve().parents[3] / "docs" / "PERMISSIONS.md"


def test_permission_doc_matches_code() -> None:
    assert DOC.read_text() == render(), (
        "docs/PERMISSIONS.md is stale; regenerate it with "
        "`python -m app.core.permissions_doc > ../docs/PERMISSIONS.md`"
    )


def test_matrix_invariants() -> None:
    # Separation of duties (§5.7): admin configures but never decides money.
    admin = ROLE_PERMISSIONS[Role.ADMIN]
    for p in (
        Permission.APPROVALS_DECIDE,
        Permission.PURCHASE_ORDERS_APPROVE,
        Permission.EXCEPTIONS_ACCEPT_FINANCIAL,
    ):
        assert p not in admin
    # Read-only auditor: no permission that changes data.
    writes = [
        p for p in ROLE_PERMISSIONS[Role.AUDITOR] if not p.value.endswith((":read", ":read_all"))
    ]
    assert writes == [], writes
    # Site supervisors never see financial reports, invoices or accounting.
    site = ROLE_PERMISSIONS[Role.SITE_SUPERVISOR]
    for p in (Permission.INVOICES_READ, Permission.REPORTS_READ, Permission.ACCOUNTING_READ):
        assert p not in site
    # Only the owner holds every permission.
    assert {r for r in Role if ROLE_PERMISSIONS[r] == frozenset(Permission)} == {Role.OWNER}
