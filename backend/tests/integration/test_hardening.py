"""Phase 10 hardening: security headers, shared rate limits, tenant-checked lookups."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.tenancy import get_in_org
from app.modules.auth.models import RateLimitEvent
from app.modules.auth.rate_limit import LoginThrottle, RateLimitedError, SlidingWindowLimiter
from app.modules.projects.models import Project
from tests.factories import make_org, make_project

pytestmark = pytest.mark.db
API = "/api/v1"


def test_security_headers_on_every_api_response(api: TestClient) -> None:
    for path, status in (("/health", 200), ("/vendors", 401), ("/no-such-route", 404)):
        r = api.get(f"{API}{path}")
        assert r.status_code == status
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "no-referrer"
        assert r.headers["content-security-policy"].startswith("default-src 'none'")
        assert "camera=()" in r.headers["permissions-policy"]
        assert "strict-transport-security" not in r.headers  # development: no HSTS
        assert r.headers["x-request-id"]
    docs = api.get(f"{API}/docs")
    assert docs.status_code == 200 and "content-security-policy" not in docs.headers


def test_hsts_and_no_docs_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_SECRET_KEY", "x" * 48)
    get_settings.cache_clear()
    try:
        client = TestClient(create_app())
        r = client.get(f"{API}/health")
        assert r.headers["strict-transport-security"].startswith("max-age=31536000")
        assert client.get(f"{API}/docs").status_code == 404
        assert client.get(f"{API}/openapi.json").status_code == 404
    finally:
        get_settings.cache_clear()


@pytest.fixture
def database_store(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("RATE_LIMIT_STORE", "database")
    get_settings.cache_clear()
    yield
    LoginThrottle().reset()
    SlidingWindowLimiter("upload", 1, 1).reset()
    get_settings.cache_clear()


def test_login_lockout_is_shared_between_processes(database_store: None) -> None:
    # Two throttle instances stand in for two API worker processes.
    process_a, process_b = LoginThrottle(per_email=3), LoginThrottle(per_email=3)
    email = "lockout-test@example.test"
    for _ in range(3):
        process_a.record_failure(email, "203.0.113.9")
    with pytest.raises(RateLimitedError):
        process_b.check(email, None)
    process_b.check("someone-else@example.test", None)  # other accounts unaffected
    with get_session_factory()() as db:
        rows = db.scalars(select(RateLimitEvent)).all()
        assert rows and all(email not in r.key_hash and len(r.key_hash) == 64 for r in rows)
        assert {r.scope for r in rows} == {"login_email", "login_ip"}
    process_a.reset(email)  # a successful sign-in clears the email counter
    process_b.check(email, None)


def test_api_login_lockout_with_database_store(database_store: None, api: TestClient) -> None:
    body = {"email": "nobody@example.test", "password": "wrong-password"}
    codes = [api.post(f"{API}/auth/login", json=body).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_get_in_org_refuses_other_tenants(db: Session) -> None:
    a, b = make_org(db, "A"), make_org(db, "B")
    project = make_project(db, a, "PA")
    assert get_in_org(db, Project, a.id, project.id) is project
    assert get_in_org(db, Project, b.id, project.id) is None


def test_deadlock_and_serialization_conflicts_are_409_not_500() -> None:
    import asyncio

    from sqlalchemy.exc import OperationalError

    from app.core.errors import _operational_error_handler

    class Orig(Exception):
        def __init__(self, sqlstate: str) -> None:
            self.sqlstate = sqlstate

    for state in ("40P01", "40001"):
        resp = asyncio.run(_operational_error_handler(None, OperationalError("x", {}, Orig(state))))  # type: ignore[arg-type]
        assert resp.status_code == 409
    with pytest.raises(OperationalError):
        asyncio.run(_operational_error_handler(None, OperationalError("x", {}, Orig("08006"))))  # type: ignore[arg-type]


def test_empty_or_unknown_timezone_is_refused(api: TestClient, db: Session) -> None:
    from app.core.permissions import Role
    from tests.factories import login, make_member

    login(api, make_member(db, make_org(db, "TZ org"), Role.OWNER))
    for tz in ("", "Mars/Base"):
        r = api.patch(f"{API}/organizations/current", json={"timezone": tz})
        assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_timezone"
    assert (
        api.patch(f"{API}/organizations/current", json={"timezone": "America/Denver"}).status_code
        == 200
    )
