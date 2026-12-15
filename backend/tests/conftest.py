"""Test configuration.

Tests run against a real PostgreSQL database given by NEMESIS_TEST_DATABASE_URL
(e.g. postgresql+psycopg://nemesis:...@localhost:5432/nemesis_test). The
schema is created with the real Alembic migrations, and every table is
truncated between tests. NEVER point this at a database holding real data.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator

import pytest

TEST_DB = os.environ.get("NEMESIS_TEST_DATABASE_URL")
if not TEST_DB:
    raise pytest.UsageError("Set NEMESIS_TEST_DATABASE_URL to a disposable PostgreSQL database to run tests")

os.environ["NEMESIS_DATABASE_URL"] = TEST_DB
os.environ["NEMESIS_SECRET_KEY"] = secrets.token_urlsafe(48)
os.environ["NEMESIS_ENV"] = "test"
os.environ["NEMESIS_LOG_JSON"] = "false"
os.environ["NEMESIS_LOG_LEVEL"] = "WARNING"
os.environ["NEMESIS_LOGIN_RATE_LIMIT_PER_MINUTE"] = "1000"
# MOCK providers are allowed ONLY here (env=test + explicit flag). Tests using
# them verify plumbing, never intelligence; real-model tests are separate.
os.environ["NEMESIS_ALLOW_MOCK_PROVIDER"] = "true"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from nemesis.core.config import get_settings  # noqa: E402
from nemesis.core.database import get_engine, get_sessionmaker, session_scope  # noqa: E402
from nemesis.domain.enums import UserRole  # noqa: E402
from nemesis.domain.models import Base  # noqa: E402
from nemesis.main import create_app  # noqa: E402
from nemesis.security import deps  # noqa: E402
from nemesis.security.users import create_user  # noqa: E402

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASSWORD = "Correct-Horse-Battery-9"


def alembic_config() -> Config:
    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "migrations"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB.replace("%", "%%"))
    return cfg


@pytest.fixture(scope="session", autouse=True)
def _migrated_database() -> Iterator[None]:
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield
    get_engine().dispose()


@pytest.fixture(autouse=True)
def _clean_state() -> Iterator[None]:
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    deps.login_rate_limiter.cache_clear()
    deps.write_rate_limiter.cache_clear()
    from nemesis.capabilities import catalog

    catalog._last_sync = float("-inf")  # tables were truncated: re-sync the capability catalogue
    yield


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as c:
        yield c


def make_user(username: str, role: UserRole, password: str = PASSWORD) -> None:
    with session_scope() as s:
        create_user(s, username=username, password=password, role=role, actor_type="system")


def login(client: TestClient, username: str, password: str = PASSWORD) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def owner(client: TestClient) -> dict[str, str]:
    make_user("owner_elij", UserRole.OWNER)
    return login(client, "owner_elij")


@pytest.fixture
def operator(client: TestClient) -> dict[str, str]:
    make_user("operator1", UserRole.OPERATOR)
    return login(client, "operator1")


@pytest.fixture
def viewer(client: TestClient) -> dict[str, str]:
    make_user("viewer1", UserRole.VIEWER)
    return login(client, "viewer1")


def reset_engine() -> None:
    """Simulate a process restart: drop pooled connections and caches."""
    get_engine().dispose()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
    get_settings.cache_clear()
