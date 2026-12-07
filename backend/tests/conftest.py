"""Shared test fixtures.

Tests always run with APP_ENV=test against the dedicated test database
(TEST_DATABASE_URL), never the development database.

Isolation: the schema is migrated once per run; each test gets a connection
with an outer transaction that is rolled back afterwards. Application code that
calls ``session.commit()`` only releases a SAVEPOINT, so nothing persists and
the append-only audit table never needs deleting.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

DEFAULT_TEST_DATABASE_URL = (
    "postgresql+psycopg://postgres:postgres@localhost:5433/construction_ops_test"
)
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL)

# Must be set before any `app` module reads settings.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["LLM_PROVIDER"] = "mock"  # tests never call a paid AI provider
os.environ["RATE_LIMIT_STORE"] = "memory"  # the database store has its own test
os.environ["OBJECT_STORAGE_LOCAL_PATH"] = tempfile.mkdtemp(prefix="cpa-test-storage-")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import Engine, create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.ai.extraction.pipeline import SessionScope  # noqa: E402
from app.ai.providers.factory import get_llm_provider  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules.ai_assist.router import ai_limiter  # noqa: E402
from app.modules.auth.rate_limit import login_throttle  # noqa: E402
from app.modules.documents.router import upload_limiter  # noqa: E402
from app.storage.provider import get_storage  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]


def alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["database_url"] = TEST_DATABASE_URL
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture
def client() -> Iterator[TestClient]:
    """App wired to the real test database (no transactional isolation)."""
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _reset_global_state() -> Iterator[None]:
    login_throttle.reset()
    upload_limiter.reset()
    ai_limiter.reset()
    yield
    get_settings.cache_clear()
    get_storage.cache_clear()
    get_llm_provider.cache_clear()


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    command.upgrade(alembic_config(), "head")
    eng = create_engine(TEST_DATABASE_URL)
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    connection = engine.connect()
    outer = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        autoflush=False,
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def api(db: Session) -> Iterator[TestClient]:
    """App whose requests share the test's rolled-back transaction."""
    app = create_app()

    def _db() -> Iterator[Session]:
        # Mirror production: a failed request must not leave pending changes behind
        # (rollback returns to the last savepoint; the test's outer transaction stays).
        try:
            yield db
        except Exception:
            db.rollback()
            raise

    app.dependency_overrides[get_db] = _db
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def worker_scope(db: Session) -> SessionScope:
    """Session scope for the background worker that reuses the test transaction."""

    @contextmanager
    def scope() -> Iterator[Session]:
        yield db

    return scope
