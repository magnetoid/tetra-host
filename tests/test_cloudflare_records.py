"""What is sent to Cloudflare for records made of parts, and how its refusals read."""

import asyncio
import json

import httpx
import pytest

from app.cache import TTLCache
from app.services.cloudflare import CloudflareClient, normalize_record
from app.services.http import ProviderAPIError


def _client(handler) -> CloudflareClient:
    return CloudflareClient(
        api_token="t", cache=TTLCache(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def _sent(method: str, **record) -> dict:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"success": True, "result": {"id": "r1"}})

    client = _client(handler)
    if method == "create":
        asyncio.run(client.create_dns_record("z", **record))
    else:
        asyncio.run(client.update_dns_record("z", "r1", **record))
    return seen[0]


@pytest.mark.parametrize("method", ["create", "update"])
@pytest.mark.parametrize(
    ("record", "data"),
    [
        ({"record_type": "SRV", "content": "5 5060 sip.acme.test", "priority": 10},
         {"priority": 10, "weight": 5, "port": 5060, "target": "sip.acme.test"}),
        # As the zone file and other panels write it, with the priority in front.
        ({"record_type": "SRV", "content": "20 5 5060 sip.acme.test"},
         {"priority": 20, "weight": 5, "port": 5060, "target": "sip.acme.test"}),
        ({"record_type": "CAA", "content": '0 issue "letsencrypt.org"'},
         {"flags": 0, "tag": "issue", "value": "letsencrypt.org"}),
        ({"record_type": "CAA", "content": "128 iodef mailto:a@acme.test"},
         {"flags": 128, "tag": "iodef", "value": "mailto:a@acme.test"}),
    ],
)
def test_records_made_of_parts(method, record, data):
    body = _sent(method, name="x.acme.test", **record)
    assert body["data"] == data
    assert "content" not in body and "priority" not in body


def test_others_are_sent_as_they_are():
    body = _sent("create", record_type="MX", name="acme.test", content="mail.acme.test", priority=10)
    assert (body["content"], body["priority"]) == ("mail.acme.test", 10) and "data" not in body


@pytest.mark.parametrize(
    ("kind", "content", "reason"),
    [
        ("SRV", "sip.acme.test", "Write an SRV record as weight, port and target, such as 5 5060 sip.example.com."),
        ("CAA", "letsencrypt.org", 'Write a CAA record as flags, tag and value, such as 0 issue "letsencrypt.org".'),
    ],
)
def test_unreadable_parts_are_refused_here(kind, content, reason):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("nothing is sent")

    with pytest.raises(ProviderAPIError) as refused:
        asyncio.run(
            _client(handler).create_dns_record("z", record_type=kind, name="x", content=content)
        )
    assert (refused.value.status_code, str(refused.value)) == (422, reason)


def test_srv_reads_back_as_it_is_written():
    """Cloudflare puts the priority into the content of some and leaves it out of others."""
    data = {"priority": 10, "weight": 5, "port": 5060, "target": "sip.acme.test"}
    for content in ("10 5 5060 sip.acme.test", "5\t5060\tsip.acme.test"):
        record = normalize_record(
            {"id": "r", "type": "SRV", "name": "_sip._tcp.acme.test", "content": content, "ttl": 1, "data": data}
        )
        assert (record.priority, record.content) == (10, "5 5060 sip.acme.test")


def test_a_refusal_gives_the_reason():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"success": False, "result": None, "errors": [
            {"code": 9005, "message": "Content for A record must be a valid IPv4 address."},
        ]})

    with pytest.raises(ProviderAPIError) as refused:
        asyncio.run(_client(handler).create_dns_record("z", record_type="A", name="x", content="no"))
    assert str(refused.value) == "Content for A record must be a valid IPv4 address."
    assert refused.value.status_code == 400


def test_a_refused_token_is_not_the_persons_session():
    """The console takes a 401 as "sign in again"."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"errors": [{"code": 1000, "message": "Invalid API Token"}]})

    with pytest.raises(ProviderAPIError) as refused:
        asyncio.run(_client(handler).list_zones())
    assert (refused.value.status_code, str(refused.value)) == (502, "Cloudflare refused the panel's access.")
