"""Tenant isolation and safe projection for Console imports."""

import asyncio

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import AdminUser, ImportRun
from app.modules.importers.service import CoolifyImporter
from tests.plugin_people import seed_people, team_id
from tests.test_plugin_guards import switch_off

API = "/api/v1/console/imports"
SECRET = "must-not-leak"


async def seed_runs():
    acme = await team_id("acme")
    other = await team_id("other")
    async with session_scope() as session:
        platform = await session.scalar(select(AdminUser).where(AdminUser.role == "platform_admin"))
        for run_id, tenant, state in (
            ("acme-run", acme, "failed"),
            ("other-run", other, "live"),
            ("platform-staged", platform.tenant_id, "staged"),
            ("platform-run", platform.tenant_id, "live"),
        ):
            session.add(ImportRun(
                id=run_id, tenant_id=tenant, project="shop", source_ref=SECRET, state=state,
                summary={
                    "services": ["web", "db", "worker", f"https://user:{SECRET}@host/"],
                    "volumes": [{"key": "pg-data", "source": SECRET, "target": SECRET}],
                    "warnings": [SECRET],
                    "ports": [{"service": "web", "host_port": 18000}],
                    "stage_probe": {"18000": "http:200", "db:5432": "closed",
                                    "worker:1234": SECRET, "foreign:1234": "tcp"},
                },
                secret_blob=SECRET, error=SECRET, created_by=SECRET,
                log=(f"[2026-12-28 11:58:00] planned by {SECRET}\n"
                     f"[2026-12-28 11:59:00] stage requested by {SECRET}\n"
                     f"[2026-12-28 12:00:00] FAILED: password={SECRET}\n"
                     f"[2026-12-28 12:01:00] {SECRET}\n"),
            ))


def test_console_imports_are_authenticated_tenant_scoped_and_redacted(client):
    people = seed_people(client)
    asyncio.run(seed_runs())
    assert client.get(API).status_code == 401
    assert client.get(f"{API}/acme-run").status_code == 401
    listing = client.get(API, headers=people.owner)
    assert listing.status_code == 200, listing.text
    summary = {
        "id": "acme-run", "project": "shop", "state": "failed",
        "services": ["web", "db", "worker"], "volumes": ["pg-data"], "actions": [],
    }
    assert listing.json() == [summary]
    assert SECRET not in listing.text
    detail = client.get(f"{API}/acme-run", headers=people.member)
    assert detail.status_code == 200, detail.text
    assert detail.headers["cache-control"] == "no-store"
    assert detail.json() == {
        **summary,
        "service_states": {
            "web": "Historical stage probe: responded",
            "db": "Historical stage probe: no response",
            "worker": "Status unavailable",
        },
        "log": "\n".join([
            "[2026-12-28 11:58:00 UTC] Import planned.",
            "[2026-12-28 11:59:00 UTC] Trial requested.",
            "[2026-12-28 12:00:00 UTC] Import failed.",
        ]),
    }
    assert SECRET not in detail.text
    missing = client.get(f"{API}/missing", headers=people.other)
    foreign = client.get(f"{API}/acme-run", headers=people.other)
    assert missing.status_code == foreign.status_code == 404
    assert missing.json() == foreign.json()
    assert client.get(f"{API}/acme-run", headers=people.platform).status_code == 404


def test_console_imports_never_offer_rollback(client, monkeypatch):
    people = seed_people(client)
    asyncio.run(seed_runs())
    settings = get_settings()
    monkeypatch.setattr(settings, "enable_provider_actions", False)
    url = f"{API}/platform-run"
    assert client.get(url, headers=people.platform).json()["actions"] == []
    monkeypatch.setattr(settings, "enable_provider_actions", True)
    assert client.get(url, headers=people.platform).json()["actions"] == []
    assert all(not run["actions"] for run in client.get(API, headers=people.platform).json())
    staged = client.get(f"{API}/platform-staged", headers=people.platform)
    assert staged.json()["actions"] == []
    assert client.get(API, headers=people.other).json()[0]["actions"] == []
    switch_off("importers")
    assert client.get(url, headers=people.platform).json()["actions"] == []


def test_console_detail_refresh_reads_latest_persisted_evidence(client, monkeypatch):
    people = seed_people(client)
    asyncio.run(seed_runs())

    def forbidden(*args, **kwargs):
        raise AssertionError("Console refresh must not construct a host importer")

    monkeypatch.setattr(CoolifyImporter, "__init__", forbidden)
    url = f"{API}/acme-run"
    before = client.get(url, headers=people.member)
    assert before.json()["service_states"]["db"] == "Historical stage probe: no response"

    async def record_probe():
        async with session_scope() as session:
            run = await session.get(ImportRun, "acme-run")
            run.summary = {
                **run.summary,
                "ports": [
                    {"service": "web", "host_port": 18000},
                    {"service": "worker", "host_port": 18000},
                ],
                "stage_exclude": ["worker"],
                "stage_probe": {
                    "18000": "tcp", "db:5432": "tcp", "db:5433": "closed", "worker:1234": "tcp",
                },
            }
            run.log += f"[2026-12-28 12:02:00] isolated trial endpoints responded: {SECRET}\n"

    asyncio.run(record_probe())
    after = client.get(url, headers=people.member)
    assert after.status_code == 200, after.text
    assert after.json()["service_states"] == {
        "web": "Status unavailable", "db": "Historical stage probe: mixed responses",
        "worker": "Status unavailable",
    }
    assert after.json()["log"].endswith("[2026-12-28 12:02:00 UTC] Isolated trial endpoints responded.")
    assert SECRET not in after.text
