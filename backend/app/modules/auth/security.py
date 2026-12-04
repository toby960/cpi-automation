"""Password hashing (argon2id) and opaque token helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 12

_hasher = PasswordHasher()  # argon2id with library-recommended parameters
# Verified against when the email is unknown, so response time does not reveal
# whether an account exists.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    return _hasher.hash(password)


def hash_demo_password(password: str) -> str:
    """Fictional demo accounts only (``make seed``): allows a short, easy password such as
    ``123`` for local testing. Refused outside development/test, so it can never weaken a
    real deployment; every other path keeps the minimum length."""
    from app.core.config import AppEnv, get_settings

    if len(password) < MIN_PASSWORD_LENGTH and get_settings().app_env not in (
        AppEnv.DEVELOPMENT,
        AppEnv.TEST,
    ):
        raise ValueError("Short demo passwords are allowed only in development or test")
    if not password:
        raise ValueError("The demo password cannot be empty")
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_matches(token: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token), expected_hash)
