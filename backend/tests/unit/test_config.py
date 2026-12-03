from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings

PG_URL = "postgresql+psycopg://u:p@localhost:5433/db"
STRONG_SECRET = "x" * 48


def make(**overrides: object) -> Settings:
    values: dict[str, object] = {"database_url": PG_URL, "app_env": "development"}
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def test_development_accepts_placeholder_secret() -> None:
    settings = make(auth_secret_key="replace-me")
    assert settings.auth_secret_key.get_secret_value() == "replace-me"


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize("secret", ["replace-me", "", "short-but-not-placeholder"])
def test_production_like_rejects_weak_secret(env: str, secret: str) -> None:
    with pytest.raises(ValidationError, match="AUTH_SECRET_KEY"):
        make(app_env=env, auth_secret_key=secret)


def test_production_accepts_strong_secret() -> None:
    assert make(app_env="production", auth_secret_key=STRONG_SECRET).is_production_like


def test_rejects_non_postgres_database() -> None:
    with pytest.raises(ValidationError, match="PostgreSQL"):
        make(database_url="sqlite:///db.sqlite3")


def test_openai_provider_requires_key_and_model() -> None:
    with pytest.raises(ValidationError, match="OPENAI_API_KEY"):
        make(llm_provider="openai")
    with pytest.raises(ValidationError, match="OPENAI_MODEL"):
        make(llm_provider="openai", openai_api_key="sk-test")
    ok = make(llm_provider="openai", openai_api_key="sk-test", openai_model="some-model")
    assert ok.llm_provider == "openai"


def test_unknown_llm_provider_rejected() -> None:
    with pytest.raises(ValidationError):
        make(llm_provider="free-for-all")


def test_secrets_are_not_exposed_in_repr() -> None:
    settings = make(auth_secret_key=STRONG_SECRET, openai_api_key="sk-very-secret")
    rendered = repr(settings) + str(settings.model_dump())
    assert STRONG_SECRET not in rendered
    assert "sk-very-secret" not in rendered
