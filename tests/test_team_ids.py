"""Databases from before multi-tenancy number their teams: ``tenants.id`` is an INTEGER there.

Everything that refers to a team holds its id as text, so the ORM can't match the two. SQL does,
because SQLite converts. Such a panel looks healthy until somebody signs in to the console.
"""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

TEST_DB_PATH = Path("data/test_tetra_host.db")  # importing it would run conftest again

# As the first version of the panel made it, with the columns that start-up added since.
NUMBERED = """
CREATE TABLE tenants (
    id INTEGER NOT NULL, name VARCHAR(255) NOT NULL, slug VARCHAR(255) NOT NULL,
    "plan" VARCHAR(100) NOT NULL, created_at DATETIME NOT NULL, is_active BOOLEAN DEFAULT 1,
    updated_at DATETIME, status VARCHAR(20) NOT NULL DEFAULT 'active',
    is_platform_scope BOOLEAN NOT NULL DEFAULT 0, plan_id VARCHAR(36), signup_ip VARCHAR(64),
    PRIMARY KEY (id)
);
CREATE UNIQUE INDEX ix_tenants_name ON tenants (name);
CREATE UNIQUE INDEX ix_tenants_slug ON tenants (slug);
"""
COLUMNS = "created_at, status, is_platform_scope, plan_id, signup_ip"


def rows(sql: str) -> list[tuple]:
    with sqlite3.connect(TEST_DB_PATH) as db:
        return db.execute(sql).fetchall()


def upgrade(to: str = "head") -> None:
    done = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", to],
        env=dict(os.environ), capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stderr


@pytest.fixture
def numbered():
    """The panel's first start, put back to how an old database holds its teams."""
    with TestClient(app):
        pass
    db = sqlite3.connect(TEST_DB_PATH)
    db.execute("ALTER TABLE tenants RENAME TO made")
    db.execute("DROP INDEX ix_tenants_slug")
    db.executescript(NUMBERED)
    db.execute(
        f"INSERT INTO tenants (id, name, slug, plan, {COLUMNS}) "
        f"SELECT 1, name, slug, 'Admin', {COLUMNS} FROM made"
    )
    db.execute(
        "INSERT INTO tenants (id, name, slug, plan, created_at, is_active) "
        "VALUES (2, 'Old', 'old', 'Free', '2026-01-01 00:00:00', 0)"
    )
    db.execute("DROP TABLE made")
    db.execute("UPDATE admin_users SET tenant_id = '1'")
    db.execute("UPDATE alembic_version SET version_num = '0011_audit_team'")
    db.commit()
    db.close()


def sign_in(client: TestClient) -> None:
    answer = client.post("/api/v1/auth/login", json={
        "email": os.environ["ADMIN_BOOTSTRAP_EMAIL"],
        "password": os.environ["ADMIN_BOOTSTRAP_PASSWORD"],
    })
    client.headers["Authorization"] = f"Bearer {answer.json()['token']}"


def test_the_console_opens_after_the_upgrade(numbered):
    upgrade()
    with TestClient(app) as client:
        sign_in(client)
        answer = client.get("/api/v1/meta/capabilities")
        assert answer.status_code == 200
        assert answer.json()["team"]["slug"] == rows("SELECT slug FROM tenants WHERE id = '1'")[0][0]


def test_teams_keep_what_they_had(numbered):
    before = rows(f"SELECT name, slug, {COLUMNS} FROM tenants WHERE id = 1")
    upgrade()
    assert rows(f"SELECT name, slug, {COLUMNS} FROM tenants WHERE id = '1'") == before
    assert rows("SELECT DISTINCT typeof(id) FROM tenants") == [("text",)]
    assert rows("SELECT id, status, updated_at FROM tenants WHERE slug = 'old'") == [
        ("2", "suspended", "2026-01-01 00:00:00"),
    ]
    assert rows("SELECT count(*) FROM admin_users a JOIN tenants t ON t.id = a.tenant_id") == [(1,)]


def test_a_new_team_can_join(numbered):
    """The old table takes numbers only, and wants a plan that nobody fills in any more."""
    upgrade()
    with TestClient(app) as client:
        sign_in(client)
        answer = client.post("/api/v1/tenants", json={"name": "Old", "slug": "new"})
        assert answer.status_code in (200, 201), answer.text


def test_the_table_is_the_same_as_in_a_new_database(numbered):
    def layout() -> list[tuple]:
        return sorted(
            (name, kind.split("(")[0], needed, key)
            for _, name, kind, needed, _, key in rows("PRAGMA table_info(tenants)")
        )

    upgrade()
    upgraded, indexes = layout(), rows("SELECT name FROM sqlite_master WHERE tbl_name = 'tenants' AND sql LIKE '%INDEX%'")
    TEST_DB_PATH.unlink()
    import app.db.session as db

    db._engine = db._session_factory = None
    with TestClient(app):
        pass
    assert upgraded == layout()
    assert indexes == rows("SELECT name FROM sqlite_master WHERE tbl_name = 'tenants' AND sql LIKE '%INDEX%'")


def test_an_upgrade_that_stopped_halfway_is_done_again(numbered):
    with sqlite3.connect(TEST_DB_PATH) as db:
        db.execute("CREATE TABLE tenants_as_text (id VARCHAR(36))")
    upgrade()
    assert rows("SELECT count(*) FROM tenants") == [(2,)]
    assert rows("SELECT name FROM sqlite_master WHERE name = 'tenants_as_text'") == []


def test_a_failed_upgrade_leaves_the_teams_alone(numbered):
    with sqlite3.connect(TEST_DB_PATH) as db:
        db.execute("DROP INDEX ix_tenants_slug")
        db.execute("CREATE INDEX ix_tenants_slug ON plans (key)")  # the last step will fail
    before = rows("SELECT * FROM tenants")
    with pytest.raises(AssertionError, match="ix_tenants_slug already exists"):
        upgrade()
    assert rows("SELECT * FROM tenants") == before
    assert rows("SELECT version_num FROM alembic_version") == [("0011_audit_team",)]


def test_a_database_with_text_ids_stays_as_it_is():
    with TestClient(app):
        pass
    before = rows("SELECT * FROM tenants"), rows("SELECT sql FROM sqlite_master WHERE name = 'tenants'")
    with sqlite3.connect(TEST_DB_PATH) as db:
        db.execute("UPDATE alembic_version SET version_num = '0011_audit_team'")
    upgrade()
    assert (rows("SELECT * FROM tenants"), rows("SELECT sql FROM sqlite_master WHERE name = 'tenants'")) == before
