"""Environment-based application settings.

Settings are validated at startup so misconfiguration fails fast with a clear
message instead of surfacing later as a confusing runtime error. Secret values
are typed as ``SecretStr`` so they never appear in reprs or logs.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]

_PLACEHOLDER_SECRETS = {"", "replace-me", "changeme", "secret"}
_MIN_SECRET_LENGTH = 32


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class LLMProviderName(StrEnum):
    MOCK = "mock"
    OPENAI = "openai"


class OCRProviderName(StrEnum):
    # Only a mock exists today: scanned documents without a text layer go to manual
    # review. A real OCR adapter plugs in behind app.ai.ocr.OCRProvider.
    MOCK = "mock"


class AccountingProviderName(StrEnum):
    MOCK = "mock"  # in-database stand-in for an external accounting system
    CSV = "csv"  # manual import: CSV download + human-confirmed external reference


class StorageProviderName(StrEnum):
    LOCAL = "local"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: AppEnv = AppEnv.DEVELOPMENT
    app_name: str = "Construction Operations Platform"
    api_base_url: str = "http://localhost:8000"
    frontend_url: str = "http://localhost:5173"
    log_level: str = "INFO"

    database_url: str = Field(min_length=1)

    auth_secret_key: SecretStr = SecretStr("replace-me")
    session_expire_minutes: int = Field(default=480, gt=0, le=60 * 24 * 7)

    llm_provider: LLMProviderName = LLMProviderName.MOCK
    # Shared (database) rate limits by default; "memory" is per process (tests, D-62).
    rate_limit_store: Literal["database", "memory"] = "database"
    # Any signed-in user may create an organization (demo/self-service). Unset means on in
    # development/test and OFF in staging/production (QA SEC-11); set it explicitly to override.
    allow_organization_signup: bool | None = None
    # The fictional demo seed refuses to run in staging/production unless this is true
    # (a hosted demo). Never set it on a deployment that holds real customer data.
    allow_demo_seed: bool = False
    # Self-service cap: a person may own at most this many organizations they created.
    max_owned_organizations: int = Field(default=5, ge=1, le=100)
    openai_api_key: SecretStr = SecretStr("")
    openai_model: str = ""

    openai_timeout_seconds: float = Field(default=60, gt=0, le=300)
    # Cost controls: AI is a fallback after the rule-based extractor, capped per org per day.
    ai_daily_call_limit_per_org: int = Field(default=25, ge=0)
    openai_image_extraction: bool = False  # vision calls cost more; opt in explicitly
    ocr_provider: OCRProviderName = OCRProviderName.MOCK
    accounting_provider: AccountingProviderName = AccountingProviderName.MOCK

    object_storage_provider: StorageProviderName = StorageProviderName.LOCAL
    object_storage_local_path: str = "storage"  # relative paths resolve against the repo root

    document_max_upload_mb: int = Field(default=25, gt=0, le=200)
    document_uploads_per_10_min: int = Field(default=60, gt=0)
    ai_extraction_max_retries: int = Field(default=3, ge=0, le=10)
    extraction_max_text_chars: int = Field(default=60_000, gt=1000)
    worker_poll_seconds: float = Field(default=2.0, gt=0)

    @property
    def storage_root(self) -> Path:
        path = Path(self.object_storage_local_path)
        return path if path.is_absolute() else REPO_ROOT / path

    @property
    def is_production_like(self) -> bool:
        return self.app_env in (AppEnv.STAGING, AppEnv.PRODUCTION)

    @property
    def organization_signup_enabled(self) -> bool:
        if self.allow_organization_signup is None:
            return not self.is_production_like
        return self.allow_organization_signup

    @model_validator(mode="after")
    def _validate_cross_field(self) -> Settings:
        if not self.database_url.startswith("postgresql"):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL")

        if self.is_production_like:
            secret = self.auth_secret_key.get_secret_value()
            if secret.lower() in _PLACEHOLDER_SECRETS or len(secret) < _MIN_SECRET_LENGTH:
                raise ValueError(
                    f"AUTH_SECRET_KEY must be a random value of at least "
                    f"{_MIN_SECRET_LENGTH} characters outside development/test"
                )

        if self.llm_provider is LLMProviderName.OPENAI and (
            not self.openai_api_key.get_secret_value() or not self.openai_model
        ):
            raise ValueError("LLM_PROVIDER=openai requires OPENAI_API_KEY and OPENAI_MODEL")

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # values come from the environment / .env
