"""Owners and admins change databases and template apps, and each change is recorded.
Members look at all of it."""

import asyncio
import re

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models.audit import AuditEvent
from app.services.docker_engine import DockerEngine
from tests.plugin_people import seed_people
from tests.test_databases import engine_fakes  # noqa: F401 (a fixture)

WRITES = [
    ("POST", "/api/v1/databases", {"name": "shop-db", "engine": "postgres"}),
    ("PATCH", "/api/v1/databases/d1", {"backup_keep": 3}),
    ("PATCH", "/api/v1/databases/schedule?environment_id=e1", {"time": "03:00", "days": 7}),
    ("DELETE", "/api/v1/databases/d1", None),
    ("POST", "/api/v1/databases/d1/link", {"project": "shop", "key": "DATABASE_URL"}),
    ("POST", "/api/v1/databases/d1/backups", None),
    ("POST", "/api/v1/databases/d1/backups/b1/restore", None),
    ("DELETE", "/api/v1/databases/d1/backups/b1", None),
    ("POST", "/api/v1/databases/d1/start", None),
    ("POST", "/api/v1/apps/install", {"slug": "ghost", "name": "blog"}),
    ("POST", "/api/v1/apps/shop/start", None),
    ("POST", "/api/v1/apps/shop/stop", None),
    ("POST", "/api/v1/apps/shop/restart", None),
    ("DELETE", "/api/v1/apps/shop", None),
    ("POST", "/api/v1/apps/shop/volumes", {"name": "uploads", "path": "/app/uploads"}),
    ("PATCH", "/api/v1/apps/shop/volumes/b1", {"attached": False}),
    ("DELETE", "/api/v1/apps/shop/volumes/b1?confirm=b1", None),
]
REFUSAL = "Only owners and admins can change this."


@pytest.mark.parametrize(("method", "address", "body"), WRITES)
def test_members_cannot_change_anything(client, method, address, body):
    people = seed_people(client)
    answer = client.request(method, address, headers=people.member, json=body)
    assert (answer.status_code, answer.json()["detail"]) == (403, REFUSAL)
    for headers in (people.owner, people.admin, people.platform):
        answer = client.request(method, address, headers=headers, json=body)
        assert answer.json().get("detail") != REFUSAL


@pytest.mark.parametrize(
    "address", ["/api/v1/databases", "/api/v1/databases/engines", "/api/v1/apps"]
)
def test_members_can_look(client, address):
    people = seed_people(client)
    assert client.get(address, headers=people.member).status_code == 200


def test_no_write_was_forgotten(client):
    """A new way to change a database or a template app needs the same check."""
    writes = {
        (method.upper(), re.sub(r"{[^}]+}", "x", path))
        for path, methods in client.app.openapi()["paths"].items()
        for method in methods
        if method != "get" and re.match(r"/api/v1/(databases|apps)(/|$)", path)
    }
    tested = {
        (m, re.sub(r"/(d1|b1|shop)(?=/|$)", "/x", a.split("?")[0]).replace("/databases/x/start", "/databases/x/x"))
        for m, a, _ in WRITES
    }
    assert writes == tested


def _events() -> list[AuditEvent]:
    async def read():
        async with session_scope() as session:
            return list(await session.scalars(select(AuditEvent).order_by(AuditEvent.id)))

    return asyncio.run(read())


def test_events_name_no_secret(client, engine_fakes, monkeypatch):  # noqa: F811
    async def restart_stack(self, project):
        return {"ok": True}

    monkeypatch.setattr(DockerEngine, "restart_stack", restart_stack)
    people = seed_people(client)
    made = client.post(
        "/api/v1/databases", json={"name": "shop-db", "engine": "postgres"}, headers=people.owner
    )
    assert made.status_code == 201, made.text
    db = made.json()["id"]
    password = client.get(f"/api/v1/databases/{db}/connection", headers=people.owner).json()["password"]
    assert client.post(f"/api/v1/databases/{db}/restart", headers=people.admin).status_code == 200
    assert client.delete(f"/api/v1/databases/{db}", headers=people.owner).status_code == 200

    events = [(e.action, e.target, e.actor_email) for e in _events() if e.action.startswith("database.")]
    assert sorted(events) == sorted([
        ("database.create", "shop-db", "owner@acme.example"),
        ("database.restart", "shop-db", "admin@acme.example"),
        ("database.delete", "shop-db", "owner@acme.example"),
    ])
    assert not any(password in f"{e.target} {e.details}" for e in _events())
