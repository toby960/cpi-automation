from __future__ import annotations

import pytest

from app.core.redaction import REDACTED, redact
from app.modules.auth import rate_limit
from app.modules.auth.rate_limit import LoginThrottle, RateLimitedError
from app.modules.auth.security import (
    hash_password,
    hash_token,
    token_matches,
    verify_password,
)


def test_password_hash_roundtrip() -> None:
    hashed = hash_password("a-long-enough-password")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "a-long-enough-password")
    assert not verify_password(hashed, "wrong-password-here")


def test_short_password_rejected() -> None:
    with pytest.raises(ValueError, match="at least"):
        hash_password("short")


def test_verify_without_hash_is_false() -> None:
    assert not verify_password(None, "anything-at-all")
    assert not verify_password("not-a-hash", "anything-at-all")


def test_token_hash_and_compare() -> None:
    assert len(hash_token("abc")) == 64
    assert token_matches("abc", hash_token("abc"))
    assert not token_matches("abd", hash_token("abc"))


def test_redaction_of_sensitive_keys() -> None:
    data = {
        "name": "Northstar Lumber",
        "password": "x",
        "tax_identifier": "12-3456789",
        "nested": {"api_key": "k", "bank_account_number": "1", "ok": 1},
        "items": [{"session_token": "t", "qty": "3"}],
        "reinforcement_type": "rebar",  # contains "ein" but is not sensitive
        "vendor_ein": "12-3456789",
    }
    result = redact(data)
    assert result["name"] == "Northstar Lumber"
    assert result["password"] == REDACTED
    assert result["tax_identifier"] == REDACTED
    assert result["nested"] == {"api_key": REDACTED, "bank_account_number": REDACTED, "ok": 1}
    assert result["items"] == [{"session_token": REDACTED, "qty": "3"}]
    assert result["reinforcement_type"] == "rebar"
    assert result["vendor_ein"] == REDACTED


def test_login_throttle_blocks_after_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: clock[0])
    throttle = LoginThrottle(per_email=3, per_ip=10, window_seconds=60)
    for _ in range(3):
        throttle.check("A@Example.test", "1.1.1.1")
        throttle.record_failure("a@example.test", "1.1.1.1")
    with pytest.raises(RateLimitedError):
        throttle.check("a@example.test", "2.2.2.2")  # case-insensitive email key
    clock[0] += 61
    throttle.check("a@example.test", "1.1.1.1")  # window expired


def test_login_throttle_per_ip() -> None:
    throttle = LoginThrottle(per_email=100, per_ip=2)
    throttle.record_failure("a@example.test", "9.9.9.9")
    throttle.record_failure("b@example.test", "9.9.9.9")
    with pytest.raises(RateLimitedError):
        throttle.check("c@example.test", "9.9.9.9")
