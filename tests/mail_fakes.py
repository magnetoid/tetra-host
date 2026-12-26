"""An in-memory Mailcow for the mail tests: what the panel asked of it, and what it holds."""

import asyncio
from dataclasses import dataclass, field
from typing import Any

import pytest

from app.config import get_settings
from app.services.cloudflare import CloudflareClient, CloudflareDNSRecord, CloudflareZone
from app.services.http import ProviderAPIError
from app.services.mailcow import (
    MailcowAlias,
    MailcowAppPassword,
    MailcowClient,
    MailcowDomain,
    MailcowMailbox,
    MailcowQuarantineItem,
)

OK = [{"type": "success", "msg": ["ok"]}]


@dataclass
class FakeMailcow:
    domains: dict[str, dict[str, Any]] = field(default_factory=dict)
    mailboxes: dict[str, dict[str, Any]] = field(default_factory=dict)
    aliases: dict[int, MailcowAlias] = field(default_factory=dict)
    app_passwords: dict[int, tuple[str, MailcowAppPassword]] = field(default_factory=dict)
    held: dict[int, MailcowQuarantineItem] = field(default_factory=dict)
    calls: list[tuple[str, tuple, dict]] = field(default_factory=list)
    silent: bool = False
    counter: int = 100
    # Mailcow's own limits on each domain, as the panel last set them.
    caps: dict[str, dict[str, int]] = field(default_factory=dict)
    # Seconds each call takes, so that requests at the same time overlap.
    delay: float = 0

    def add_domain(self, name: str, quota_mb: int = 10240) -> None:
        self.domains[name] = {"quota_mb": quota_mb}

    def add_mailbox(self, address: str, quota_mb: int = 1024, used_mb: int = 0) -> None:
        self.mailboxes[address] = {"quota_mb": quota_mb, "used_mb": used_mb, "name": ""}

    def hold(self, rcpt: str, subject: str = "Hello") -> int:
        self.counter += 1
        self.held[self.counter] = MailcowQuarantineItem(
            id=self.counter, subject=subject, sender="someone@elsewhere.example", rcpt=rcpt
        )
        return self.counter

    def _check(self) -> None:
        if self.silent:
            raise ProviderAPIError(service="Mailcow", message="Mailcow did not answer.", status_code=503)


@pytest.fixture
def mailcow(monkeypatch) -> FakeMailcow:
    settings = get_settings()
    monkeypatch.setattr(settings, "enable_provider_actions", True)
    monkeypatch.setattr(settings, "mailcow_url", "https://mailcow.internal.example")
    monkeypatch.setattr(settings, "mailcow_api_key", "test-key")
    fake = FakeMailcow()

    def wrap(name, fn):
        async def method(self, *args, **kwargs):
            fake._check()
            fake.calls.append((name, args, kwargs))
            if fake.delay:
                await asyncio.sleep(fake.delay)
            return fn(*args, **kwargs)

        monkeypatch.setattr(MailcowClient, name, method)

    def list_domains(refresh=False):
        return [
            MailcowDomain(
                domain_name=name,
                mailboxes=sum(1 for a in fake.mailboxes if a.endswith(f"@{name}")),
                aliases=sum(1 for a in fake.aliases.values() if a.domain == name),
                quota_bytes=d["quota_mb"] * 1024 * 1024,
            )
            for name, d in sorted(fake.domains.items())
        ]

    def list_mailboxes(refresh=False):
        return [
            MailcowMailbox(
                username=address, name=m["name"], domain=address.split("@", 1)[1],
                quota_bytes=m["quota_mb"] * 1024 * 1024, quota_used_bytes=m["used_mb"] * 1024 * 1024,
                active=m.get("active", True), off=not m.get("active", True),
            )
            for address, m in sorted(fake.mailboxes.items())
        ]

    def create_domain(domain, **kwargs):
        fake.add_domain(domain, kwargs.get("quota_mb", 10240))
        return OK

    def set_domain_caps(domain, *, max_mailboxes, quota_mb):
        fake.caps[domain] = {"mailboxes": max_mailboxes, "quota_mb": quota_mb}
        return OK

    def delete_domain(domain):
        if any(a.endswith(f"@{domain}") for a in fake.mailboxes):
            raise ProviderAPIError(service="Mailcow", message=f"domain_not_empty {domain}", status_code=422)
        fake.domains.pop(domain, None)
        return OK

    def create_mailbox(local_part, domain, *, password, name="", quota_mb=3072, force_pw_update=False):
        fake.mailboxes[f"{local_part}@{domain}"] = {"quota_mb": quota_mb, "used_mb": 0, "name": name}
        return OK

    def edit_mailbox(username, *, quota_mb=None, name=None, active=None, password=None):
        if quota_mb is not None and username in fake.mailboxes:
            fake.mailboxes[username]["quota_mb"] = quota_mb
        if active is not None and username in fake.mailboxes:
            fake.mailboxes[username]["active"] = active
        return OK

    def delete_mailbox(username):
        fake.mailboxes.pop(username, None)
        return OK

    def create_alias(address, goto):
        fake.counter += 1
        fake.aliases[fake.counter] = MailcowAlias(
            id=fake.counter, address=address, goto=goto, domain=address.split("@", 1)[-1]
        )
        return OK

    def delete_alias(alias_id):
        fake.aliases.pop(int(alias_id), None)
        return OK

    def create_app_password(mailbox, *, app_name, password, protocols=None):
        fake.counter += 1
        fake.app_passwords[fake.counter] = (mailbox, MailcowAppPassword(id=fake.counter, name=app_name))
        return OK

    def delete_app_password(app_passwd_id):
        fake.app_passwords.pop(int(app_passwd_id), None)
        return OK

    def act_on_quarantine(ids, action):
        for i in ids:
            fake.held.pop(int(i), None)
        return OK

    for name, fn in {
        "list_domains": list_domains,
        "list_mailboxes": list_mailboxes,
        "list_aliases": lambda refresh=False: sorted(fake.aliases.values(), key=lambda a: a.id),
        "create_domain": create_domain,
        "delete_domain": delete_domain,
        "create_mailbox": create_mailbox,
        "edit_mailbox": edit_mailbox,
        "delete_mailbox": delete_mailbox,
        "create_alias": create_alias,
        "delete_alias": delete_alias,
        "get_dkim": lambda domain: {"dkim_selector": "dkim", "dkim_txt": f"v=DKIM1;k=rsa;p=KEY-{domain}"},
        "generate_dkim": lambda *a, **k: OK,
        "assign_relayhost": lambda *a, **k: OK,
        "set_domain_caps": set_domain_caps,
        "list_relayhosts": lambda: [],
        "create_relayhost": lambda *a, **k: OK,
        "list_app_passwords": lambda mailbox: [p for m, p in fake.app_passwords.values() if m == mailbox],
        "create_app_password": create_app_password,
        "delete_app_password": delete_app_password,
        "list_quarantine": lambda: sorted(fake.held.values(), key=lambda h: h.id),
        "act_on_quarantine": act_on_quarantine,
        "delete_quarantine": lambda ids: act_on_quarantine(ids, "delete"),
    }.items():
        wrap(name, fn)
    return fake


@dataclass
class FakeCloudflare:
    zones: dict[str, str] = field(default_factory=dict)  # id -> name
    records: dict[str, list[CloudflareDNSRecord]] = field(default_factory=dict)  # zone id -> records
    # Cloudflare lists zones but can't list their records.
    records_unreadable: bool = False

    def add_zone(self, zone_id: str, name: str) -> None:
        self.zones[zone_id] = name
        self.records.setdefault(zone_id, [])

    def add_record(self, zone_id: str, kind: str, name: str, content: str, priority: int | None = None) -> None:
        records = self.records.setdefault(zone_id, [])
        records.append(CloudflareDNSRecord(id=f"r{len(records) + 1}", type=kind, name=name, content=content, ttl=1, priority=priority))


@pytest.fixture
def cloudflare(monkeypatch) -> FakeCloudflare:
    fake = FakeCloudflare()

    async def list_zones(self, refresh=False):
        return [CloudflareZone(id=i, name=n, status="active") for i, n in sorted(fake.zones.items())]

    async def list_dns_records(self, zone_id, refresh=False):
        if fake.records_unreadable:
            raise ProviderAPIError(service="Cloudflare", message="Cloudflare is silent.", status_code=503)
        return list(fake.records.get(zone_id, []))

    async def create_dns_record(self, zone_id, record_type, name, content, ttl=1, proxied=False, priority=None):
        fake.add_record(zone_id, record_type, name, content, priority)
        return {"success": True}

    monkeypatch.setattr(CloudflareClient, "is_configured", lambda self: True)
    monkeypatch.setattr(CloudflareClient, "list_zones", list_zones)
    monkeypatch.setattr(CloudflareClient, "list_dns_records", list_dns_records)
    monkeypatch.setattr(CloudflareClient, "create_dns_record", create_dns_record)
    return fake
