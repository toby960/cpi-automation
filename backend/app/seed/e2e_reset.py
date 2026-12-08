"""Recreate the browser-test database from scratch: drop, create, migrate, seed.

``python -m app.seed.e2e_reset`` (run by ``make e2e``). Browser tests create records, so
they get their own database and never touch development data. The database name must end
in ``_e2e``; anything else is refused, so this can never drop the development database.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

DEFAULT_URL = "postgresql+psycopg://postgres:postgres@localhost:5433/construction_ops_e2e"
URL = os.environ.get("E2E_DATABASE_URL", DEFAULT_URL)
# Must be set before any `app` module reads settings.
os.environ["DATABASE_URL"] = URL
os.environ.setdefault("APP_ENV", "development")

import psycopg  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import AppEnv, get_settings  # noqa: E402
from app.seed.demo import DEFAULT_DEMO_PASSWORD, seed  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[2]


def main() -> int:
    url = make_url(URL)
    name = url.database or ""
    if not name.endswith("_e2e"):
        print(f"Refusing to reset '{name}': the name must end in _e2e.", file=sys.stderr)
        return 1
    if get_settings().app_env not in (AppEnv.DEVELOPMENT, AppEnv.TEST):
        print("Refusing to reset a database outside development/test.", file=sys.stderr)
        return 1

    admin = url.set(drivername="postgresql", database="postgres")
    with psycopg.connect(admin.render_as_string(hide_password=False), autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')  # name checked above
        conn.execute(f'CREATE DATABASE "{name}"')

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["database_url"] = URL
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")

    engine = create_engine(URL)
    with Session(engine) as db:
        report = seed(db, os.environ.get("SEED_DEMO_PASSWORD", DEFAULT_DEMO_PASSWORD), full=True)
        db.commit()
    engine.dispose()
    print(f"E2E database '{name}' recreated: {report.created} demo records seeded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
