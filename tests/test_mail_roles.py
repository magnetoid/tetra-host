"""Owners and admins change mail, and each change is recorded. Members look at all of it.
Relay hosts carry the platform's sending credentials: only platform admins see them."""

import asyncio
import re

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import TenantResource
from app.models.audit import AuditEvent
from app.models.tenant_resource import (
    PROVIDER_CLOUDFLARE,
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_DNS_ZONE,
    RESOURCE_TYPE_MAIL_DOMAIN,
    RESOURCE_TYPE_MAILBOX,
)
from tests.mail_fakes import mailcow  # noqa: F401 (a fixture)
from tests.plugin_people import seed_people, team_id

API = "/api/v1"
WRITES = [
    ("POST", "/mail/domains", {"domain": "acme.example"}),
    ("DELETE", "/mail/domains/acme.example", None),
    ("POST", "/mail/mailboxes", {"local_part": "hi", "domain": "acme.example", "password": "a-long-password-1"}),
    ("PATCH", "/mail/mailboxes/hi@acme.example", {"quota_mb": 512}),
    ("DELETE", "/mail/mailboxes/hi@acme.example", None),
    ("POST", "/mail/mailboxes/hi@acme.example/app-passwords", {"app_name": "phone"}),
    ("DELETE", "/mail/mailboxes/hi@acme.example/app-passwords/7", None),
    ("POST", "/mail/mailboxes/hi@acme.example/restore", {"backup_id": "none"}),
    ("POST", "/mail/aliases", {"address": "sales@acme.example", "goto": "hi@acme.example"}),
    ("DELETE", "/mail/aliases/3", None),
    ("POST", "/mail/quarantine/actions", {"ids": [1], "action": "release"}),
    ("POST", "/mail/quarantine/delete", {"ids": [1]}),
    ("POST", "/mail/domains/acme.example/records", None),
]
REFUSAL = "Only owners and admins can change this."


@pytest.mark.parametrize(("method", "address", "body"), WRITES)
def test_members_cannot_change_mail(client, mailcow, method, address, body):  # noqa: F811
    people = seed_people(client)
    answer = client.request(method, API + address, headers=people.member, json=body)
    assert (answer.status_code, answer.json()["detail"]) == (403, REFUSAL)
    for headers in (people.owner, people.admin, people.platform):
        answer = client.request(method, API + address, headers=headers, json=body)
        assert answer.json().get("detail") != REFUSAL


@pytest.mark.parametrize("address", ["/mail", "/mail/aliases", "/mail/quarantine"])
def test_members_can_look(client, mailcow, address):  # noqa: F811
    people = seed_people(client)
    assert client.get(API + address, headers=people.member).status_code == 200


def test_no_write_was_forgotten(client):
    """A new way to change mail needs the same check (relay hosts have their own)."""
    writes = {
        (method.upper(), re.sub(r"{[^}]+}", "x", path))
        for path, methods in client.app.openapi()["paths"].items()
        for method in methods
        if method != "get" and re.match(r"/api/v1/mail(/|$)", path) and "relayhosts" not in path
    }
    tested = {
        (m, API + re.sub(r"/(acme\.example|hi@acme\.example|7|3)(?=/|$)", "/x", a)) for m, a, _ in WRITES
    }
    assert writes <= tested, writes - tested


@pytest.mark.parametrize(("method", "body"), [("GET", None), ("POST", {"hostname": "smtp.example", "username": "u", "password": "p"})])
def test_relay_hosts_are_for_platform_admins(client, mailcow, method, body):  # noqa: F811
    people = seed_people(client)
    for headers in (people.owner, people.admin, people.member):
        answer = client.request(method, f"{API}/mail/relayhosts", headers=headers, json=body)
        assert (answer.status_code, answer.json()["detail"]) == (403, "Platform admin only.")
    assert client.request(method, f"{API}/mail/relayhosts", headers=people.platform, json=body).status_code < 400


async def _own(slug: str, *, zone: str = "", domains: tuple[str, ...] = (), mailboxes: tuple[str, ...] = ()) -> None:
    team = await team_id(slug)
    async with session_scope() as session:
        rows = [(PROVIDER_MAILCOW, RESOURCE_TYPE_MAIL_DOMAIN, d) for d in domains]
        rows += [(PROVIDER_MAILCOW, RESOURCE_TYPE_MAILBOX, m) for m in mailboxes]
        if zone:
            rows.append((PROVIDER_CLOUDFLARE, RESOURCE_TYPE_DNS_ZONE, zone))
        session.add_all(
            TenantResource(tenant_id=team, provider=p, resource_type=t, external_id=e, display_name=e)
            for p, t, e in rows
        )


def _events() -> list[tuple[str, str, str]]:
    async def read():
        async with session_scope() as session:
            return [(e.action, e.target, e.details) for e in await session.scalars(select(AuditEvent).order_by(AuditEvent.id))]

    return asyncio.run(read())


def test_each_change_is_recorded_and_names_no_secret(client, mailcow):  # noqa: F811
    people = seed_people(client)
    mailcow.add_domain("acme.example")
    asyncio.run(_own("acme", domains=("acme.example",)))
    secret, again = "first-secret-Password-1", "second-secret-Password-2"
    h = people.owner

    made = client.post(f"{API}/mail/mailboxes", headers=h, json={"local_part": "hi", "domain": "acme.example", "password": secret, "quota_mb": 256})
    assert made.status_code == 200, made.text
    assert client.patch(f"{API}/mail/mailboxes/hi@acme.example", headers=h, json={"quota_mb": 512}).status_code == 200
    assert client.patch(f"{API}/mail/mailboxes/hi@acme.example", headers=h, json={"password": again}).status_code == 200
    assert client.post(f"{API}/mail/aliases", headers=h, json={"address": "sales@acme.example", "goto": "hi@acme.example"}).status_code == 200
    alias = next(iter(mailcow.aliases))
    assert client.delete(f"{API}/mail/aliases/{alias}", headers=h).status_code == 200
    held = mailcow.hold("hi@acme.example")
    assert client.post(f"{API}/mail/quarantine/actions", headers=h, json={"ids": [held], "action": "release"}).status_code == 200
    assert client.delete(f"{API}/mail/mailboxes/hi@acme.example", headers=h).status_code == 200

    events = _events()
    assert sorted((a, t) for a, t, _ in events) == sorted([
        ("mail.mailbox_add", "hi@acme.example"),
        ("mail.mailbox_update", "hi@acme.example"),
        ("mail.mailbox_update", "hi@acme.example"),
        ("mail.alias_add", "sales@acme.example"),
        ("mail.alias_delete", "sales@acme.example"),
        ("mail.held_release", "acme.example"),
        ("mail.mailbox_delete", "hi@acme.example"),
    ])
    assert sorted(d for a, _, d in events if a == "mail.mailbox_update") == ["password", "quota 512"]
    assert not any(secret in str(e) or again in str(e) for e in events)
