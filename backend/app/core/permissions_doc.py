"""Render the role -> permission matrix as Markdown (docs/PERMISSIONS.md).

``python -m app.core.permissions_doc > ../docs/PERMISSIONS.md``. A test fails if the
committed document and the code disagree, so the matrix reviewed by a customer is the one
the server enforces."""

from __future__ import annotations

from app.core.permissions import PROJECT_SCOPED_ROLES, ROLE_PERMISSIONS, Permission, Role

HEADER = """# Permission matrix

Generated from `backend/app/core/permissions.py` by `python -m app.core.permissions_doc`.
Do not edit by hand: `tests/unit/test_permissions_doc.py` fails if this file is out of date.

The server enforces every permission on every request; the UI only hides what a role
cannot do. Project-scoped roles ({scoped}) see only projects they are assigned to or manage.
Admin configures the system but cannot decide approvals or accept financial variances (§5.7).
"""

SHORT = {
    Role.OWNER: "Owner",
    Role.ADMIN: "Admin",
    Role.FINANCE_CONTROLLER: "Finance",
    Role.AP_SPECIALIST: "AP",
    Role.PROCUREMENT_MANAGER: "Procure",
    Role.PROJECT_MANAGER: "PM",
    Role.SITE_SUPERVISOR: "Site",
    Role.AUDITOR: "Auditor",
}


def render() -> str:
    roles = list(Role)
    scoped = ", ".join(r.value for r in roles if r in PROJECT_SCOPED_ROLES)
    lines = [HEADER.format(scoped=scoped), ""]
    lines.append("| Permission | " + " | ".join(SHORT[r] for r in roles) + " |")
    lines.append("|---|" + "|".join(":-:" for _ in roles) + "|")
    for p in Permission:
        marks = " | ".join("✓" if p in ROLE_PERMISSIONS[r] else "" for r in roles)
        lines.append(f"| `{p.value}` | {marks} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(render(), end="")
