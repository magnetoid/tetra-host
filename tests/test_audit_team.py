"""Who changed what: events belong to the team of the person who made the change."""

import asyncio
import csv
from datetime import UTC, datetime

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text

from alembic import command
from app.db import session_scope
from app.db.session import _REPO_ROOT, ALEMBIC_INI
from app.models import Tenant, TenantResource
from app.models.audit import AuditEvent
from app.models.tenant_resource import (
    PROVIDER_CLOUDFLARE,
    PROVIDER_DOCKER,
    RESOURCE_TYPE_APP,
    RESOURCE_TYPE_DNS_ZONE,
)
from app.services.cloudflare import CloudflareDNSRecord, CloudflareZone
from app.services.http import ProviderAPIError
from tests.plugin_people import seed_people, team_id

CLIENT = "app.services.cloudflare.CloudflareClient."
RECORDS = "/api/v1/dns/zones/zone-a/records"
KEY = "google-site-verification=very-private"


async def _seed_resources() -> None:
    team = await team_id("acme")
    async with session_scope() as session:
        session.add_all(
            TenantResource(
                tenant_id=team, provider=provider, resource_type=kind, external_id=external,
                display_name=external,
            )
            for provider, kind, external in (
                (PROVIDER_DOCKER, RESOURCE_TYPE_APP, "blog"),
                (PROVIDER_CLOUDFLARE, RESOURCE_TYPE_DNS_ZONE, "zone-a"),
            )
        )


def _events() -> list[AuditEvent]:
    async def read() -> list[AuditEvent]:
        async with session_scope() as session:
            rows = await session.scalars(select(AuditEvent).order_by(AuditEvent.created_at))
            return list(rows)

    return asyncio.run(read())


@pytest.fixture
def people(client, monkeypatch):
    people = seed_people(client)
    asyncio.run(_seed_resources())

    async def zones(self, refresh=False):
        return [CloudflareZone(id="zone-a", name="acme.example", status="active")]

    async def records(self, zone_id, refresh=False):
        return [CloudflareDNSRecord(id="rec-1", type="TXT", name="acme.example", content=KEY, ttl=1)]

    async def done(self, *args, **kwargs):
        return {"result": {"recs_added": 3}}

    monkeypatch.setattr(CLIENT + "list_zones", zones)
    monkeypatch.setattr(CLIENT + "list_dns_records", records)
    for name in (
        "create_dns_record", "update_dns_record", "delete_dns_record", "import_dns_records",
        "update_zone_setting", "update_dnssec", "purge_cache",
    ):
        monkeypatch.setattr(CLIENT + name, done)
    return people


def test_event_belongs_to_the_team(client, people):
    team = asyncio.run(team_id("acme"))
    added = client.post(
        "/api/v1/domains", headers=people.owner, json={"project": "blog", "hostname": "www.acme.example"}
    )
    assert added.status_code == 200, added.text
    assert client.delete(f"/api/v1/domains/{added.json()['id']}", headers=people.admin).status_code == 200

    assert [(e.tenant_id, e.actor_email, e.action, e.target) for e in _events()] == [
        (team, "owner@acme.example", "domain.add", "www.acme.example"),
        (team, "admin@acme.example", "domain.delete", "www.acme.example"),
    ]


def test_every_dns_change_is_recorded(client, people):
    record = {"type": "A", "name": "shop", "content": "192.0.2.1"}
    zone = "/api/v1/dns/zones/zone-a"
    for method, address, body in (
        ("post", RECORDS, record),
        ("put", f"{RECORDS}/rec-9", record),
        ("delete", f"{RECORDS}/rec-1", None),
        ("post", f"{zone}/import", {"bind": "shop 1 IN A 192.0.2.1\n"}),
        ("patch", f"{zone}/settings", {"setting": "ssl", "value": "full"}),
        ("patch", f"{zone}/dnssec", {"status": "active"}),
        ("post", f"{zone}/purge", {"everything": True}),
    ):
        answer = client.request(method, address, headers=people.owner, json=body)
        assert answer.status_code == 200, answer.text

    assert [(e.action, e.target, e.details) for e in _events()] == [
        ("dns.record_add", "acme.example", "A shop"),
        ("dns.record_change", "acme.example", "A shop"),
        ("dns.record_delete", "acme.example", "TXT acme.example"),
        ("dns.import", "acme.example", "1 records"),
        ("dns.setting", "acme.example", "ssl: full"),
        ("dns.dnssec", "acme.example", "active"),
        ("dns.purge", "acme.example", "everything"),
    ]


def test_failed_change_leaves_no_event(client, people, monkeypatch):
    async def refused(self, *args, **kwargs):
        raise ProviderAPIError(service="Cloudflare", message="Record exists.", status_code=400)

    monkeypatch.setattr(CLIENT + "create_dns_record", refused)
    answer = client.post(
        RECORDS, headers=people.owner, json={"type": "A", "name": "shop", "content": "192.0.2.1"}
    )
    assert answer.status_code == 400
    assert client.post(
        "/api/v1/domains", headers=people.owner, json={"project": "blog", "hostname": "no"}
    ).status_code == 422
    assert _events() == []


def test_txt_content_is_not_recorded(client, people):
    body = {"type": "TXT", "name": "acme.example", "content": KEY}
    assert client.post(RECORDS, headers=people.owner, json=body).status_code == 200
    assert client.put(f"{RECORDS}/rec-1", headers=people.owner, json=body).status_code == 200
    assert client.delete(f"{RECORDS}/rec-1", headers=people.owner).status_code == 200
    events = _events()
    assert len(events) == 3
    assert not any("private" in f"{e.target} {e.details}" for e in events)


async def _record_two(team: str) -> None:
    """The older one was made with no team, the newer one in Acme."""
    async with session_scope() as session:
        session.add(AuditEvent(
            actor_email="root@tetra.example", action="tenant.approve", target="acme",
            created_at=datetime(2026, 12, 1, tzinfo=UTC),
        ))
        session.add(AuditEvent(
            tenant_id=team, actor_email="owner@acme.example", action="domain.add",
            target="www.acme.example", created_at=datetime(2026, 12, 2, tzinfo=UTC),
        ))


def _team_name(client, people) -> str:
    return client.get("/api/v1/auth/me", headers=people.owner).json()["tenant_name"]


def test_the_audit_log_names_the_team(client, people):
    asyncio.run(_record_two(asyncio.run(team_id("acme"))))
    events = client.get("/api/v1/audit", headers=people.platform).json()["events"]
    assert [(e["action"], e["team"]) for e in events] == [
        ("domain.add", _team_name(client, people)), ("tenant.approve", ""),
    ]


def test_the_overview_and_the_csv_name_the_team(client, people):
    asyncio.run(_record_two(asyncio.run(team_id("acme"))))
    name = _team_name(client, people)
    overview = client.get("/api/v1/admin/overview", headers=people.platform).json()
    assert [e["team"] for e in overview["recent_events"]] == [name, ""]
    rows = list(csv.reader(
        client.get("/api/v1/audit/export.csv", headers=people.platform).text.splitlines()
    ))
    assert [row[-2] for row in rows] == ["team", name, ""]


def test_times_say_that_they_are_utc(client, people):
    """SQLite gives them back without a zone, which a browser takes for its own."""
    asyncio.run(_record_two(asyncio.run(team_id("acme"))))
    page = client.get("/api/v1/audit", headers=people.platform).json()
    overview = client.get("/api/v1/admin/overview", headers=people.platform).json()
    file = client.get("/api/v1/audit/export.csv", headers=people.platform).text
    expected = ["2026-12-02T00:00:00+00:00", "2026-12-01T00:00:00+00:00"]
    assert [e["created_at"] for e in page["events"]] == expected
    assert [e["created_at"] for e in overview["recent_events"]] == expected
    assert [row[0] for row in csv.reader(file.splitlines())][1:] == expected


def test_the_csv_holds_no_formulas(client, people):
    """A team picks its own name, and a platform admin opens the file in a spreadsheet."""
    async def rename() -> None:
        async with session_scope() as session:
            team = await session.get(Tenant, await team_id("acme"))
            team.name = '=HYPERLINK("https://evil.example","Open")'

    asyncio.run(_record_two(asyncio.run(team_id("acme"))))
    asyncio.run(rename())
    file = client.get("/api/v1/audit/export.csv", headers=people.platform).text
    assert next(row for row in csv.reader(file.splitlines()) if row[2] == "domain.add")[-2] == (
        """'=HYPERLINK("https://evil.example","Open")"""
    )


def test_an_event_of_a_team_that_is_gone_has_no_name(client, people):
    asyncio.run(_record_two("no-such-team"))
    events = client.get("/api/v1/audit", headers=people.platform).json()["events"]
    assert [e["team"] for e in events] == ["", ""]


def test_older_events_have_no_team(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'older.db'}")
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(_REPO_ROOT / "alembic"))
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE audit_events (id VARCHAR(36) PRIMARY KEY, actor_email VARCHAR(255) NOT NULL, "
            "action VARCHAR(120) NOT NULL, target VARCHAR(255) NOT NULL, details TEXT NOT NULL, "
            "created_at DATETIME NOT NULL)"
        ))
        conn.execute(text(
            "INSERT INTO audit_events VALUES ('1', 'a@b.example', 'plan.change', 't', '', '2026-12-01')"
        ))
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(text("INSERT INTO alembic_version VALUES ('0010_deployment_details')"))
        config.attributes["connection"] = conn
        command.upgrade(config, "0011_audit_team")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT id, tenant_id FROM audit_events")).all() == [("1", None)]
        assert "ix_audit_events_tenant_id" in {
            index["name"] for index in inspect(conn).get_indexes("audit_events")
        }
    engine.dispose()
