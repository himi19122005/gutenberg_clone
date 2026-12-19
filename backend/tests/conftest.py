"""Test setup: a separate PostgreSQL database (pgr_test) migrated from scratch with Alembic.

Set PGR_TEST_DATABASE_URL to point elsewhere. The database is dropped and recreated at the
start of each test session, so never point it at real data.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

TEST_URL = os.environ.get("PGR_TEST_DATABASE_URL", "postgresql+psycopg://pgr:pgr@localhost:5432/pgr_test")
os.environ["PGR_DATABASE_URL"] = TEST_URL
os.environ.setdefault("PGR_DATA_DIR", tempfile.mkdtemp(prefix="pgr-test-"))
os.environ.setdefault("PGR_LEXICON_PATH", "/data/pgr/lexicon.pkl.gz")
os.environ.setdefault("PGR_SECRET_KEY", "test-secret-key-test-secret-key-0123456789")
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

FIXTURES = Path(__file__).parent / "fixtures"
BACKEND = Path(__file__).parent.parent


def _recreate_db() -> None:
    """Create the test database if needed, then wipe its schema (works without superuser rights)."""
    import psycopg

    base, name = TEST_URL.replace("+psycopg", "").rsplit("/", 1)
    assert name.endswith("_test"), "refusing to reset a database whose name doesn't end in _test"
    with psycopg.connect(base + "/postgres", autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            c.execute(f'CREATE DATABASE "{name}"')
    with psycopg.connect(f"{base}/{name}", autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")


@pytest.fixture(scope="session", autouse=True)
def database():
    _recreate_db()
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture()
def db():
    from app.db import SessionLocal

    s = SessionLocal()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


@pytest.fixture(scope="session")
def client(database):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def make_user(client, email, password="password-123", name="Tester"):
    r = client.post("/api/auth/register", json={"email": email, "password": password, "display_name": name})
    assert r.status_code in (200, 201), r.text
    return r.cookies.get("pgr_session")
