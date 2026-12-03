"""Integration tests against the Compose Postgres 16 test database."""

from __future__ import annotations

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from tests.conftest import TEST_DATABASE_URL, alembic_config

pytestmark = pytest.mark.db


def test_database_is_postgres_16_or_newer() -> None:
    engine = create_engine(TEST_DATABASE_URL)
    with engine.connect() as conn:
        version_num = int(conn.execute(text("SHOW server_version_num")).scalar_one())
    engine.dispose()
    assert version_num >= 160000


def test_migrations_upgrade_downgrade_roundtrip() -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    engine = create_engine(TEST_DATABASE_URL)
    with engine.connect() as conn:
        has_citext = conn.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'citext'")
        ).scalar()
    engine.dispose()
    assert has_citext == 1


def test_readiness_ok_with_database(client: TestClient) -> None:
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
