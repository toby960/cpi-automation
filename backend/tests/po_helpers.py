"""Shared helpers for purchase-order, receiving and invoice integration tests."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi.testclient import TestClient

from app.modules.projects.models import Project
from app.modules.users.models import User
from tests.factories import login

API = "/api/v1"


@dataclass
class World:
    procurement: User
    pm: User
    controller: User
    owner: User
    site: User
    other_site: User
    project: Project
    vendor_id: str
    cost_code_id: str


def as_user(api: TestClient, user: User) -> TestClient:
    api.cookies.clear()
    api.headers.pop("x-csrf-token", None)
    return login(api, user)


def po_body(w: World, qty: str = "100", price: str = "120.00", **extra: Any) -> dict[str, Any]:
    return {
        "project_id": str(w.project.id),
        "vendor_id": w.vendor_id,
        "lines": [
            {
                "description": "W12x26 steel beam (fictional)",
                "quantity_ordered": qty,
                "unit_of_measure": "ea",
                "unit_price": price,
                "cost_code_id": w.cost_code_id,
            }
        ],
        **extra,
    }


def post(
    client: TestClient, path: str, body: dict[str, Any] | None = None, expect: int = 200
) -> dict[str, Any]:
    r = client.post(f"{API}{path}", json=body or {})
    assert r.status_code == expect, r.text
    result: dict[str, Any] = r.json()
    return result


def approvers_for(w: World, total: float) -> list[User]:
    """Who signs under the demo tiers (CLAUDE.md §5.6)."""
    if total >= 15000:
        return [w.owner]
    if total >= 5000:
        return [w.pm, w.controller]
    return [w.pm]


def sent_po(api: TestClient, w: World, qty: str = "100", price: str = "120.00") -> dict[str, Any]:
    """Create -> submit -> approve (per tier) -> send."""
    as_user(api, w.procurement)
    po = post(api, "/purchase-orders", po_body(w, qty, price), 201)
    po = post(api, f"/purchase-orders/{po['id']}/submit", {"version": po["version"]})
    for user in approvers_for(w, float(po["total_amount"])):
        as_user(api, user)
        po = post(api, f"/purchase-orders/{po['id']}/approve", {"version": po["version"]})
    assert po["status"] == "approved"
    as_user(api, w.procurement)
    return post(api, f"/purchase-orders/{po['id']}/send", {"version": po["version"]})


def receive(
    api: TestClient,
    po: dict[str, Any],
    accepted: str,
    delivered: str | None = None,
    expect: int = 201,
    **extra: Any,
) -> dict[str, Any]:
    body = {
        "purchase_order_id": po["id"],
        "lines": [
            {
                "purchase_order_line_id": po["lines"][0]["id"],
                "quantity_delivered": delivered or accepted,
                "quantity_accepted": accepted,
                **extra.pop("line", {}),
            }
        ],
        **extra,
    }
    r = api.post(f"{API}/deliveries", json=body)
    assert r.status_code == expect, r.text
    result: dict[str, Any] = r.json()
    return result
