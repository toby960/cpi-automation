from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.auth.dependencies import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from app.modules.auth.models import UserSession
from app.modules.users.models import UserStatus
from tests.factories import PASSWORD, login, make_member, make_org, make_user

pytestmark = pytest.mark.db


def test_login_sets_cookies_and_returns_context(api: TestClient, db: Session) -> None:
    org = make_org(db, "ABC Construction Group (test)")
    user = make_member(db, org, Role.AP_SPECIALIST, full_name="Avery AP")

    response = api.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})

    assert response.status_code == 200
    body = response.json()
    assert body["user"]["email"] == user.email
    assert body["active_organization"]["organization_id"] == str(org.id)
    assert body["active_organization"]["role"] == "ap_specialist"
    assert "vendors:read" in body["active_organization"]["permissions"]
    assert "vendors:manage" not in body["active_organization"]["permissions"]
    set_cookie = response.headers.get_list("set-cookie")
    session_cookie = next(c for c in set_cookie if c.startswith(f"{SESSION_COOKIE}="))
    assert "HttpOnly" in session_cookie
    assert "SameSite=lax" in session_cookie
    assert any(c.startswith(f"{CSRF_COOKIE}=") for c in set_cookie)


def test_session_token_is_stored_hashed(api: TestClient, db: Session) -> None:
    user = make_member(db, make_org(db), Role.AUDITOR)
    login(api, user)
    raw = api.cookies.get(SESSION_COOKIE)
    stored = db.scalars(select(UserSession).where(UserSession.user_id == user.id)).one()
    assert raw and stored.token_hash != raw and len(stored.token_hash) == 64


def test_email_lookup_is_case_insensitive(api: TestClient, db: Session) -> None:
    user = make_member(db, make_org(db), Role.AUDITOR, email="Mixed.Case@Example.test")
    response = api.post(
        "/api/v1/auth/login", json={"email": "mixed.case@example.TEST", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["user"]["id"] == str(user.id)


@pytest.mark.parametrize("scenario", ["wrong_password", "unknown_email", "disabled_user"])
def test_failed_logins_share_one_generic_error(api: TestClient, db: Session, scenario: str) -> None:
    org = make_org(db)
    user = make_member(db, org, Role.AUDITOR)
    email, password = user.email, PASSWORD
    if scenario == "wrong_password":
        password = "not-the-password"
    elif scenario == "unknown_email":
        email = "nobody@example.test"
    else:
        user.status = UserStatus.DISABLED
        db.flush()

    response = api.post("/api/v1/auth/login", json={"email": email, "password": password})

    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Invalid email or password"
    failures = db.scalars(select(AuditLog).where(AuditLog.action == "auth.login_failed")).all()
    assert len(failures) == 1
    assert password not in str(failures[0].before_json) + str(failures[0].after_json)


def test_login_is_rate_limited(api: TestClient, db: Session) -> None:
    user = make_member(db, make_org(db), Role.AUDITOR)
    for _ in range(5):
        r = api.post("/api/v1/auth/login", json={"email": user.email, "password": "wrong-pass"})
        assert r.status_code == 401
    blocked = api.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"


def test_me_requires_authentication(api: TestClient) -> None:
    response = api.get("/api/v1/users/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_forged_session_cookie_rejected(api: TestClient) -> None:
    api.cookies.set(SESSION_COOKIE, "forged-token-value")
    assert api.get("/api/v1/users/me").status_code == 401


def test_mutation_requires_csrf_header(api: TestClient, db: Session) -> None:
    user = make_member(db, make_org(db), Role.AUDITOR)
    login(api, user)
    csrf = api.headers.pop(CSRF_HEADER)

    assert api.post("/api/v1/auth/logout").json()["error"]["code"] == "csrf_failed"
    wrong = api.post("/api/v1/auth/logout", headers={CSRF_HEADER: "wrong"})
    assert wrong.status_code == 403
    ok = api.post("/api/v1/auth/logout", headers={CSRF_HEADER: csrf})
    assert ok.status_code == 200


def test_logout_revokes_session(api: TestClient, db: Session) -> None:
    user = make_member(db, make_org(db), Role.AUDITOR)
    login(api, user)
    stolen_cookie = api.cookies.get(SESSION_COOKIE)
    assert api.post("/api/v1/auth/logout").status_code == 200

    api.cookies.set(SESSION_COOKIE, stolen_cookie or "")
    assert api.get("/api/v1/users/me").status_code == 401
    actions = db.scalars(select(AuditLog.action).where(AuditLog.actor_id == user.id)).all()
    assert {"auth.login", "auth.logout"} <= set(actions)


def test_expired_session_rejected(api: TestClient, db: Session) -> None:
    user = make_member(db, make_org(db), Role.AUDITOR)
    login(api, user)
    stored = db.scalars(select(UserSession).where(UserSession.user_id == user.id)).one()
    stored.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.flush()
    assert api.get("/api/v1/users/me").status_code == 401


def test_disabling_user_invalidates_existing_session(api: TestClient, db: Session) -> None:
    user = make_member(db, make_org(db), Role.AUDITOR)
    login(api, user)
    user.status = UserStatus.DISABLED
    db.flush()
    assert api.get("/api/v1/users/me").status_code == 401


def test_user_without_membership_can_sign_in_but_has_no_org(api: TestClient, db: Session) -> None:
    user = make_user(db)
    login(api, user)
    me = api.get("/api/v1/users/me").json()
    assert me["active_organization"] is None
    response = api.get("/api/v1/organizations/current")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "no_active_organization"
