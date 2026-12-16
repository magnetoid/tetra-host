"""Two people change the same record: the second one is told, and nothing is lost."""

import pytest

from app.config import get_settings
from app.services.cloudflare import CloudflareDNSRecord
from app.services.http import ProviderAPIError
from tests.plugin_people import seed_people

PATH = "/api/v1/dns/zones/z1/records/r1"
SEEN = {"type": "MX", "name": "acme.example", "content": "old.example", "ttl": 1, "proxied": None, "priority": 10}
CHANGE = {"type": "MX", "name": "acme.example", "content": "mine.example", "priority": 10}


@pytest.fixture
def cloudflare(monkeypatch):
    monkeypatch.setattr(get_settings(), "cloudflare_api_token", "t")
    state = {"records": [CloudflareDNSRecord(id="r1", **SEEN)], "sent": [], "fresh": []}

    async def records(self, zone_id, refresh=False):
        state["fresh"].append(refresh)
        if state["records"] is None:
            raise ProviderAPIError(service="Cloudflare", message="Cloudflare is down.", status_code=502)
        return state["records"]

    async def update(self, zone_id, record_id, *args, **kwargs):
        state["sent"].append(record_id)
        return {"ok": True}

    async def zones(self, refresh=False):
        return []

    for name, fake in {"list_dns_records": records, "update_dns_record": update, "list_zones": zones}.items():
        monkeypatch.setattr(f"app.services.cloudflare.CloudflareClient.{name}", fake)
    return state


def put(client, **more):
    return client.put(PATH, headers=seed_people(client).platform, json={**CHANGE, **more})


def test_an_unchanged_record_is_saved(client, cloudflare):
    assert put(client, was=SEEN).status_code == 200
    assert cloudflare["sent"] == ["r1"] and cloudflare["fresh"][0] is True


@pytest.mark.parametrize(
    "change", [{"content": "theirs.example"}, {"priority": 20}, {"ttl": 300}, {"name": "x.acme.example"}]
)
def test_a_record_that_changed_meanwhile_is_kept(client, cloudflare, change):
    cloudflare["records"] = [CloudflareDNSRecord(id="r1", **{**SEEN, **change})]
    answer = put(client, was=SEEN)
    assert (answer.status_code, answer.json()["detail"]) == (
        409, "Somebody changed this record meanwhile. The list shows it as it is now.",
    )
    assert cloudflare["sent"] == []


def test_a_record_that_is_gone(client, cloudflare):
    cloudflare["records"] = []
    answer = put(client, was=SEEN)
    assert (answer.status_code, answer.json()["detail"]) == (404, "This record no longer exists.")


def test_nothing_is_changed_unseen(client, cloudflare):
    cloudflare["records"] = None
    assert put(client, was=SEEN).status_code == 502
    assert cloudflare["sent"] == []


def test_the_command_line_sends_what_it_wants(client, cloudflare):
    cloudflare["records"] = []
    assert put(client).status_code == 200
