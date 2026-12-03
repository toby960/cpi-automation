"""Per-organization control settings: matching, receiving and extraction tolerances.

Stored as decimal strings in ``organizations.settings_json``. Changes are audited with
before/after values and a reason. The matching policy version is a hash of the effective
matching settings, so every stored match records exactly which tolerances it used.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.ai.extraction.validation import DEFAULT_CRITICAL_THRESHOLD, DEFAULT_ROUNDING_TOLERANCE
from app.core.money import to_json_safe
from app.core.tenancy import OrgContext
from app.modules.audit.service import record_audit
from app.modules.matching import engine
from app.modules.organizations.models import Organization

_M = engine.Policy()
DEFAULTS: dict[str, dict[str, Any]] = {
    "matching": {
        "price_tolerance_pct": str(_M.price_tolerance_pct),
        "price_tolerance_amount": str(_M.price_tolerance_amount),
        "quantity_tolerance_pct": str(_M.quantity_tolerance_pct),
        "rounding_tolerance": str(_M.rounding_tolerance),
    },
    "receiving": {"over_receipt_tolerance_pct": "0"},
    "extraction": {
        "critical_threshold": str(DEFAULT_CRITICAL_THRESHOLD),
        "rounding_tolerance": str(DEFAULT_ROUNDING_TOLERANCE),
    },
}
SECTIONS = tuple(DEFAULTS)


def effective(org: Organization) -> dict[str, dict[str, Any]]:
    stored = org.settings_json or {}
    return {
        section: {
            key: str(stored.get(section, {}).get(key, default)) for key, default in keys.items()
        }
        for section, keys in DEFAULTS.items()
    }


def matching_version(org: Organization) -> str:
    from app.modules.invoices.service import _policy  # local import: avoid an import cycle

    return _policy(org).version


def update(
    db: Session, ctx: OrgContext, org: Organization, values: dict[str, Any], reason: str
) -> None:
    before = effective(org)
    new = dict(org.settings_json or {})
    for section in SECTIONS:
        new[section] = {**new.get(section, {}), **to_json_safe(values[section])}
    org.settings_json = new
    after = effective(org)
    changed = {s: {k: v for k, v in after[s].items() if before[s][k] != v} for s in SECTIONS}
    changed = {s: v for s, v in changed.items() if v}
    if changed:
        record_audit(
            db,
            ctx=ctx,
            action="organization.settings_changed",
            entity_type="organization",
            entity_id=org.id,
            before={s: {k: before[s][k] for k in v} for s, v in changed.items()},
            after={**changed, "matching_policy_version": matching_version(org)},
            reason=reason,
        )
