"""Accounting provider adapters (CLAUDE.md §3.4).

The core domain builds a canonical bill payload; provider-specific mapping belongs
inside an adapter. Every adapter must support ``find_bill`` by idempotency key so
an attempt whose result is unknown (timeout) can be reconciled before retrying.

Adapters:
* ``MockAccountingProvider`` - an in-database stand-in, available without credentials.
* CSV mode has no adapter: AP downloads a CSV, imports it by hand, and records the
  reference the accounting system assigned (``manual-confirm``).
* QuickBooks Online is deferred until sandbox credentials exist (see docs/INTEGRATIONS.md).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.accounting.models import MockAccountingBill

SessionScope = Callable[[], AbstractContextManager[Session]]


class AccountingError(Exception):
    def __init__(self, safe_message: str) -> None:
        super().__init__(safe_message)
        self.safe_message = safe_message


class AccountingTransientError(AccountingError):
    """Timeout / 5xx / rate limit: the outcome is unknown and may be retried after reconciling."""


class AccountingPermanentError(AccountingError):
    """Validation or authorization failure: retrying the same request will not help."""


@dataclass(frozen=True)
class ProviderHealth:
    ok: bool
    detail: str


@dataclass(frozen=True)
class ProviderCapabilities:
    push_bills: bool
    find_by_idempotency_key: bool
    manual_confirmation: bool


class AccountingProvider(Protocol):
    name: str
    capabilities: ProviderCapabilities

    def create_bill(
        self, organization_id: uuid.UUID, idempotency_key: str, payload: dict[str, Any]
    ) -> str:
        """Create a bill and return the provider's external reference."""
        ...

    def find_bill(self, organization_id: uuid.UUID, idempotency_key: str) -> str | None:
        """Return the external reference of a bill created with this key, if any."""
        ...

    def health(self) -> ProviderHealth: ...  # pragma: no cover - protocol


CAPABILITIES = {
    "mock": ProviderCapabilities(
        push_bills=True, find_by_idempotency_key=True, manual_confirmation=False
    ),
    "csv": ProviderCapabilities(
        push_bills=False, find_by_idempotency_key=False, manual_confirmation=True
    ),
}


class MockAccountingProvider:
    """Behaves like an external API: it commits in its own session, independent of ours."""

    name = "mock"
    capabilities = CAPABILITIES["mock"]

    def __init__(self, session_scope: SessionScope) -> None:
        self._scope = session_scope

    def create_bill(
        self, organization_id: uuid.UUID, idempotency_key: str, payload: dict[str, Any]
    ) -> str:
        if not payload.get("vendor_ref"):
            raise AccountingPermanentError("Vendor reference is not recognised by the provider")
        external_id = f"MOCK-BILL-{uuid.uuid4().hex[:10].upper()}"
        with self._scope() as db:
            db.add(
                MockAccountingBill(
                    organization_id=organization_id,
                    idempotency_key=idempotency_key,
                    external_id=external_id,
                    payload_json=payload,
                )
            )
            db.commit()
        return external_id

    def find_bill(self, organization_id: uuid.UUID, idempotency_key: str) -> str | None:
        with self._scope() as db:
            return db.scalars(
                select(MockAccountingBill.external_id)
                .where(
                    MockAccountingBill.organization_id == organization_id,
                    MockAccountingBill.idempotency_key == idempotency_key,
                )
                .order_by(MockAccountingBill.created_at)
                .limit(1)
            ).first()

    @staticmethod
    def health() -> ProviderHealth:
        return ProviderHealth(True, "Mock accounting provider (development only; no real system)")


class FaultInjectingMockProvider(MockAccountingProvider):
    """Test double. ``faults`` is consumed one per ``create_bill`` call:
    ``timeout_after_receive`` stores the bill then raises a timeout (scenario 9);
    ``timeout_before_receive`` raises without storing; ``reject`` is permanent."""

    def __init__(self, session_scope: SessionScope, faults: list[str]) -> None:
        super().__init__(session_scope)
        self.faults = list(faults)
        self.create_calls = 0
        self.find_calls = 0

    def create_bill(
        self, organization_id: uuid.UUID, idempotency_key: str, payload: dict[str, Any]
    ) -> str:
        self.create_calls += 1
        fault = self.faults.pop(0) if self.faults else None
        if fault == "timeout_before_receive":
            raise AccountingTransientError("Accounting provider timed out")
        if fault == "reject":
            raise AccountingPermanentError("Provider rejected the bill: account is closed")
        external_id = super().create_bill(organization_id, idempotency_key, payload)
        if fault == "timeout_after_receive":
            raise AccountingTransientError("Accounting provider timed out")
        return external_id

    def find_bill(self, organization_id: uuid.UUID, idempotency_key: str) -> str | None:
        self.find_calls += 1
        return super().find_bill(organization_id, idempotency_key)


def get_accounting_provider(name: str, session_scope: SessionScope) -> AccountingProvider:
    if name == "mock":
        return MockAccountingProvider(session_scope)
    raise AccountingPermanentError(f"Provider '{name}' cannot push bills")
