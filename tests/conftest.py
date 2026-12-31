import os
import re
from contextlib import contextmanager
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

if os.environ["DATABASE_URL"].startswith("postgresql"):
    # Every test has an event loop of its own, and a connection stays with the loop it was made in.
    os.environ.setdefault("DATABASE_POOL_SIZE", "0")

import databases  # noqa: E402

TEST_DB_PATH = databases.SQLITE_FILE

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.main import app  # noqa: E402


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


@pytest.fixture(scope="session")
def _new_database(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("database")
    databases.new(folder)
    return folder


def pytest_collection_modifyitems(items) -> None:
    other = "needs_sqlite" if databases.ON_POSTGRES else "needs_postgres"
    for item in items:
        if item.get_closest_marker(other) is not None:
            item.add_marker(pytest.mark.skip(reason="about the other database"))


@pytest.fixture(autouse=True)
def _isolate_test_db(request, _new_database):
    """Give every test (not only those using ``client``) a database and an engine of its own.
    One marked ``empty_database`` starts with nothing, as a server does the first time."""
    if request.node.get_closest_marker("empty_database") is None:
        databases.copy(_new_database)
    else:
        databases.empty()
    yield
    databases.forget()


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


@pytest.fixture(autouse=True)
def _nothing_is_slow(monkeypatch):
    """On a busy computer everything takes long, and a test would read what an earlier question got."""
    from app.services import slow_answers

    monkeypatch.setattr(slow_answers, "KEPT_FOR", 0)


@pytest.fixture(autouse=True)
def _empty_server(request, monkeypatch):
    """Nothing runs on the server that the panel didn't start, no image has labels, and nobody asks a
    real Docker about it. Tests of these questions, and those with a real Docker, use the real ones."""
    if request.node.path.name.startswith("test_real_"):
        return

    async def nothing(self) -> set[str]:
        return set()

    async def none(self, image: str) -> dict[str, str]:
        return {}

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.names_in_use", nothing)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.labels_of", none)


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
_TOO_NEW = re.compile(r"\bNULLS (FIRST|LAST)\b|\)\s*FILTER\s*\(", re.IGNORECASE)
_RETURNING = re.compile(r"^\s*(UPDATE|DELETE)\b.*\bRETURNING\b", re.IGNORECASE | re.DOTALL)


@contextmanager
def _refusing(check):
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    def refuse(conn, cursor, statement, parameters, context, executemany):
        check(statement, parameters, executemany)

    event.listen(Engine, "before_cursor_execute", refuse)
    try:
        yield
    finally:
        event.remove(Engine, "before_cursor_execute", refuse)


@pytest.fixture(autouse=True)
def no_newer_sql():
    """Refuses, in every test, what the SQLite of enterprise Linux 8 (3.26) wouldn't take. The whole suite
    also runs on such a system on GitHub; this finds the same on any computer."""
    def check(statement, parameters, executemany):
        assert not _TOO_NEW.search(statement), f"SQLite 3.26 doesn't understand: {statement}"

    with _refusing(check):
        yield


@pytest.fixture
def older_sqlite():
    """Refuses more, for code that asks for it itself. SQLAlchemy uses RETURNING by its own choice where
    the SQLite is newer, so not every test can have this."""
    def check(statement, parameters, executemany):
        assert not _RETURNING.search(statement), f"SQLite 3.26 doesn't understand: {statement}"
        # Up to 999 values in one statement; 32,766 since 3.32.
        assert executemany or len(parameters or ()) <= 999, f"SQLite 3.26 doesn't take {len(parameters)} values"

    with _refusing(check):
        yield
