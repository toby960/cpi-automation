"""Per-organization AI feature switches and the shared daily call cap (plan §3.3, D-29).

Switches live in ``organizations.settings_json["ai"]["features"]``. Every feature is OFF
unless an administrator turns it on (the demo seed turns them on, with the mock provider).
The cap is shared with document extraction, so total spend stays predictable.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.tenancy import OrgContext
from app.modules.audit.service import record_audit
from app.modules.organizations.models import Organization

FEATURES: dict[str, str] = {
    "line_matching": "Suggest the PO / requisition line for supplier wording",
    "vendor_po_candidates": "Suggest the vendor and purchase order for an invoice",
    "exception_summary": "Summarise an exception and suggest a next step",
    "requisition_check": "Check a material request for missing details",
    "email_polish": "Improve the wording of supplier emails",
    "ask_data": "Answer questions from the read-only reports",
    "anomaly_flags": "Flag unusual prices, quantities and split invoices (statistics, no AI)",
}
# Providers whose calls cost nothing and do not count toward the daily cap.
FREE_PROVIDERS = ("mock", "rules", "human_review", "none")


class FeatureDisabledError(AppError):
    status_code = 409
    code = "ai_feature_disabled"


def states(org: Organization) -> dict[str, bool]:
    stored = ((org.settings_json or {}).get("ai") or {}).get("features") or {}
    return {name: stored.get(name) is True for name in FEATURES}


def enabled(org: Organization, feature: str) -> bool:
    return states(org).get(feature, False)


def require_enabled(db: Session, organization_id: uuid.UUID, feature: str) -> Organization:
    org = db.get_one(Organization, organization_id)
    if not enabled(org, feature):
        raise FeatureDisabledError(
            "This AI feature is turned off for your organization",
            details={"feature": feature},
        )
    return org


def set_states(
    db: Session, ctx: OrgContext, org: Organization, values: dict[str, bool], reason: str
) -> None:
    unknown = set(values) - set(FEATURES)
    if unknown:
        raise AppError("Unknown AI feature", details={"features": sorted(unknown)})
    before = states(org)
    settings: dict[str, Any] = dict(org.settings_json or {})
    ai = dict(settings.get("ai") or {})
    ai["features"] = {**before, **{k: bool(v) for k, v in values.items()}}
    settings["ai"] = ai
    org.settings_json = settings
    after = states(org)
    changed = {k: v for k, v in after.items() if before[k] != v}
    if changed:
        record_audit(
            db,
            ctx=ctx,
            action="organization.ai_features_changed",
            entity_type="organization",
            entity_id=org.id,
            before={k: before[k] for k in changed},
            after=changed,
            reason=reason,
        )


def _day_start() -> datetime:
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def suggestion_calls_today(db: Session, organization_id: uuid.UUID) -> int:
    from app.modules.ai_assist.models import AISuggestion, SuggestionSource

    return int(
        db.scalar(
            select(func.count())
            .select_from(AISuggestion)
            .where(
                AISuggestion.organization_id == organization_id,
                AISuggestion.source == SuggestionSource.AI,
                AISuggestion.provider.notin_(FREE_PROVIDERS),
                AISuggestion.created_at >= _day_start(),
            )
        )
        or 0
    )


def calls_today(db: Session, organization_id: uuid.UUID) -> int:
    """Paid AI calls today: extraction and suggestions together (one shared cap)."""
    from app.ai.extraction.pipeline import extraction_calls_today

    return extraction_calls_today(db, organization_id) + suggestion_calls_today(db, organization_id)


def cap_reached(db: Session, organization_id: uuid.UUID, provider_name: str) -> bool:
    if provider_name in FREE_PROVIDERS:
        return False
    return calls_today(db, organization_id) >= get_settings().ai_daily_call_limit_per_org
