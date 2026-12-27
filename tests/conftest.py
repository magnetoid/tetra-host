import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("APP_SECRET", "test-secret-key")
os.environ.setdefault("APP_ENV", "development")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./data/test_tetra_host.db")
os.environ.setdefault("ALLOWED_HOSTS_RAW", "127.0.0.1,localhost,testserver")
os.environ.setdefault("ADMIN_BOOTSTRAP_EMAIL", "admin@example.com")
os.environ.setdefault("ADMIN_BOOTSTRAP_PASSWORD", "supersecurepassword")
os.environ.setdefault("ADMIN_BOOTSTRAP_NAME", "Test Admin")
os.environ.setdefault("SCHEDULER_ENABLED", "false")

TEST_DB_PATH = Path("data/test_tetra_host.db")

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.main import app  # noqa: E402


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


@pytest.fixture(autouse=True)
def _isolate_test_db():
    """Give every test (not only those using ``client``) a fresh DB file AND a fresh async
    engine. Resetting the cached engine per test prevents the module-level engine from binding
    to one test's (now-closed) event loop and erroring in a later test's ``asyncio.run``."""
    import app.db.session as _dbsession

    Path("data").mkdir(exist_ok=True)
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()
    _dbsession._engine = None
    _dbsession._session_factory = None
    yield
    _dbsession._engine = None
    _dbsession._session_factory = None
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


@pytest.fixture(autouse=True)
def _no_dns(monkeypatch):
    """Tests ask no DNS server. Those of a lookup itself put their own in place."""
    from app.modules.domains import dns_lookup
    from app.services import git_ssh, git_web

    async def silent(kind: str, name: str) -> list[str]:
        raise dns_lookup.DnsSilent

    async def somewhere(host: str) -> str:
        return "140.82.121.4"

    monkeypatch.setattr(dns_lookup, "look_up", silent)
    async def one(host: str) -> list[str]:
        return [await somewhere(host)]

    monkeypatch.setattr(git_ssh, "public_address", somewhere)
    monkeypatch.setattr(git_web, "public_addresses", one)


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def authenticated_client(client: TestClient) -> TestClient:
    login_page = client.get("/auth/login")
    csrf_token = extract_csrf_token(login_page.text)
    response = client.post(
        "/auth/login",
        data={
            "email": os.environ["ADMIN_BOOTSTRAP_EMAIL"],
            "password": os.environ["ADMIN_BOOTSTRAP_PASSWORD"],
            "csrf_token": csrf_token,
            "next_url": "/dashboard",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    return client


# NULLS FIRST and LAST came with SQLite 3.30, an answer from UPDATE and DELETE with 3.35.
_TOO_NEW = re.compile(r"\bNULLS (FIRST|LAST)\b|^\s*(UPDATE|DELETE)\b.*\bRETURNING\b", re.IGNORECASE | re.DOTALL)


@pytest.fixture
def older_sqlite():
    """Refuses what the SQLite of enterprise Linux 8 (3.26) wouldn't take. The whole suite also runs on
    such a system on GitHub; this finds the same on any computer."""
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    def refuse(conn, cursor, statement, parameters, context, executemany):
        assert not _TOO_NEW.search(statement), f"SQLite 3.26 doesn't understand: {statement}"
        # Up to 999 values in one statement; 32,766 since 3.32.
        assert executemany or len(parameters or ()) <= 999, f"SQLite 3.26 doesn't take {len(parameters)} values"

    event.listen(Engine, "before_cursor_execute", refuse)
    yield
    event.remove(Engine, "before_cursor_execute", refuse)
