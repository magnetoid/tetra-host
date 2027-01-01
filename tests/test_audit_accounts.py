"""Whose log an event is in when platform staff work in another account, and what it may tell."""

import asyncio

from app.config import get_settings
from app.db import session_scope
from app.models import TenantResource
from app.models.tenant_resource import PROVIDER_MAILCOW, RESOURCE_TYPE_MAIL_DOMAIN
from app.modules.mail.service import MailService
from app.modules.reseller.service import ResellerService
from app.services.cloudflare import CloudflareClient, CloudflareZone
from tests.reseller_fakes import providers  # noqa: F401
from tests.test_audit_complete import acme  # noqa: F401


def seen(acme) -> list[tuple[str, str, str, str]]:  # noqa: F811
    """What the account's owner reads, the oldest first."""
    rows = acme.call("GET", "/console/activity")["events"]
    return [(e["actor"], e["action"], e["target"], e["details"]) for e in reversed(rows)]


def test_a_bucket_and_a_key(acme, providers):  # noqa: F811
    bucket = acme.call("POST", "/storage/buckets", {"name": "assets", "project": "shop"})["name"]
    key = acme.call("POST", "/ai/keys", {"label": "bot", "limit": 5, "project": "shop"})["hash"]
    acme.call("DELETE", f"/storage/buckets/{bucket}", who=acme.people.platform)
    acme.call("PATCH", f"/ai/keys/{key}", {"disabled": True}, acme.people.platform)
    acme.call("DELETE", f"/ai/keys/{key}", who=acme.people.platform)
    here = f"{acme.team}/shop"
    assert seen(acme)[2:] == [
        ("Platform staff", "storage.delete", here, "assets"), ("Platform staff", "ai.pause", here, "bot"),
        ("Platform staff", "ai.revoke", here, "bot"),
    ]
    # Nothing is left in the panel of what is gone.
    assert acme.call("GET", "/storage/buckets") == []


def test_a_zone(acme, monkeypatch):  # noqa: F811
    async def zones(self, refresh=False):
        return [CloudflareZone(id="z1", name="acme.example", status="active")]

    async def create(self, *args, **kwargs):
        return {"id": "r1"}

    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    monkeypatch.setattr(get_settings(), "cloudflare_api_token", "cf")
    monkeypatch.setattr(CloudflareClient, "list_zones", zones)
    monkeypatch.setattr(CloudflareClient, "create_dns_record", create)
    record = {"type": "A", "name": "www", "content": "192.0.2.1"}
    acme.call("POST", "/dns/zones/z1/records", record, acme.people.platform)
    assert seen(acme) == [("Platform staff", "dns.record_add", "acme.example", "A www")]


def test_mail(acme, monkeypatch):  # noqa: F811
    async def seed():
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id=acme.team, provider=PROVIDER_MAILCOW, resource_type=RESOURCE_TYPE_MAIL_DOMAIN,
                external_id="acme.example", display_name="acme.example",
            ))

    async def nothing(self, *args, **kwargs):
        return None

    asyncio.run(seed())
    for name in ("edit_mailbox_for_tenant", "delete_mailbox_for_tenant", "create_alias_for_tenant"):
        monkeypatch.setattr(MailService, name, nothing)
    boss = acme.people.platform
    acme.call("PATCH", "/mail/mailboxes/ann@acme.example", {"active": False}, boss)
    acme.call("DELETE", "/mail/mailboxes/ann@acme.example", who=boss)
    acme.call("POST", "/mail/aliases", {"address": "all@acme.example", "goto": "ann@acme.example"}, boss)
    assert [(e[0], e[1], e[2]) for e in seen(acme)] == [
        ("Platform staff", "mail.mailbox_update", "ann@acme.example"),
        ("Platform staff", "mail.mailbox_delete", "ann@acme.example"),
        ("Platform staff", "mail.alias_add", "all@acme.example"),
    ]


def test_an_account_isnt_told_which_staff(acme):  # noqa: F811
    """A stranger who signs up and is refused may not learn how somebody of the platform signs in."""
    boss = acme.people.platform
    acme.call("POST", "/tenants/acme/suspend", who=boss)
    acme.call("POST", "/tenants/acme/reactivate", who=boss)
    assert {e[0] for e in seen(acme)} == {"Platform staff"}
    audit = acme.call("GET", "/audit?account=acme", who=boss)
    assert "Platform staff" not in str(audit) and "@" in str(audit)


def test_the_name_is_asked_before_cloudflare_changes_anything(acme, monkeypatch):  # noqa: F811
    """After the change the panel has begun to write, and nobody else could until Cloudflare answers."""
    order = []

    async def zones(self, refresh=False):
        order.append("name")
        return [CloudflareZone(id="z1", name="acme.example", status="active")]

    async def change(self, *args, **kwargs):
        order.append("change")
        return {}

    monkeypatch.setattr(CloudflareClient, "list_zones", zones)
    monkeypatch.setattr(ResellerService, "activate_plan_for_tenant", change)
    monkeypatch.setattr(ResellerService, "activate_service_for_tenant", change)
    acme.call("POST", "/cloudflare/zones/z1/subscription", {"rate_plan_id": "pro"})
    acme.call("POST", "/cloudflare/zones/z1/services/argo/activate")
    assert order == ["name", "change"] * 2


def test_an_address_leaves_its_secrets_out(acme):  # noqa: F811
    check = {"name": "Front", "url": "https://me:hush@acme.example:8443/health?token=hush#hush"}
    acme.call("POST", "/account/monitors", check)
    acme.call("POST", "/console/projects/shop/uptime", check)
    details = [e[3] for e in seen(acme)]
    assert details == ["Front, https://acme.example:8443/health"] * 2
