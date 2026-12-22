"""`GET /api/v1/cloudflare/zones`: the team's zones with their plan and the services turned on."""

import asyncio

from app.config import get_settings
from app.db import session_scope
from app.models import TenantResource
from app.services.cloudflare import CloudflareClient, normalize_zone
from app.services.http import ProviderAPIError
from tests.plugin_people import seed_people, team_id


def _zones(monkeypatch, *, billing: bool) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "cloudflare_api_token", "cf-token")
    monkeypatch.setattr(settings, "enable_provider_actions", True)
    monkeypatch.setattr(settings, "reseller_cloudflare_billing_enabled", billing)

    async def list_zones(self, refresh=False):
        return [normalize_zone({"id": z, "name": f"{z}.example", "status": "active"}) for z in ("ours", "theirs", "free")]

    async def get_zone_subscription(self, zone_id):
        if zone_id == "free":
            raise ProviderAPIError(service="Cloudflare", message="No subscription.", status_code=404)
        return {"id": "sub1", "price": 20, "currency": "USD", "frequency": "monthly",
                "rate_plan": {"id": "pro", "public_name": "Pro Plan"}}

    monkeypatch.setattr(CloudflareClient, "list_zones", list_zones)
    monkeypatch.setattr(CloudflareClient, "get_zone_subscription", get_zone_subscription)


def _own(slug: str, *zones: str, services: tuple[str, ...] = ()) -> None:
    async def go():
        async with session_scope() as session:
            team = await team_id(slug)
            for zone in zones:
                session.add(TenantResource(tenant_id=team, provider="cloudflare", resource_type="dns_zone",
                                           external_id=zone, display_name=f"{zone}.example"))
            for service in services:
                session.add(TenantResource(tenant_id=team, provider="cloudflare", resource_type="cloudflare_service",
                                           external_id=service, display_name=service.split(":", 1)[1]))

    asyncio.run(go())


def test_the_team_sees_its_zones_with_plan_and_services(client, monkeypatch):
    people = seed_people(client)
    _zones(monkeypatch, billing=True)
    _own("acme", "ours", "free", services=("ours:service:argo", "ours:plan:pro"))
    _own("other", "theirs", services=("theirs:service:workers",))

    answer = client.get("/api/v1/cloudflare/zones", headers=people.owner)
    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "configured": True,
        "can_buy": True,
        "zones": [
            {"id": "ours", "name": "ours.example", "plan": "Pro Plan", "price": 20.0, "currency": "USD",
             "frequency": "monthly", "services": ["argo"]},
            {"id": "free", "name": "free.example", "plan": "", "price": 0.0, "currency": "",
             "frequency": "", "services": []},
        ],
    }


def test_without_billing_nothing_can_be_bought(client, monkeypatch):
    people = seed_people(client)
    _zones(monkeypatch, billing=False)
    body = client.get("/api/v1/cloudflare/zones", headers=people.member).json()
    assert body["can_buy"] is False and body["zones"] == []


def test_without_cloudflare_it_says_so(client, monkeypatch):
    people = seed_people(client)
    monkeypatch.setattr(get_settings(), "cloudflare_api_token", "")
    assert client.get("/api/v1/cloudflare/zones", headers=people.owner).json() == {
        "configured": False, "can_buy": False, "zones": [],
    }
