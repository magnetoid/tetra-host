"""The provider HTTP contract: request_json NEVER leaks raw transport/parse errors.

Callers' best-effort paths catch ProviderAPIError only — a raw httpx.ConnectTimeout
or json.JSONDecodeError escaping request_json breaks every such path (this orphaned
mail domains before the fix: crash after provider-create rolled back ownership).
"""

import asyncio

import httpx
import pytest

from app.cache import TTLCache
from app.config import Settings
from app.services.cloudflare import CloudflareClient
from app.services.glitchtip import GlitchtipClient
from app.services.hetzner import HetznerClient
from app.services.http import ProviderAPIError, request_json
from app.services.mailcow import MailcowClient
from app.services.openrouter import OpenRouterClient
from app.services.r2 import R2Client


def _call(handler, **kwargs):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return asyncio.run(
        request_json(client, service="Test", method="GET", url="https://x.test/y", **kwargs)
    )


def test_connect_timeout_becomes_provider_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("boom")

    with pytest.raises(ProviderAPIError):
        _call(handler, max_attempts=2)


def test_pool_timeout_becomes_provider_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.PoolTimeout("exhausted")

    with pytest.raises(ProviderAPIError):
        _call(handler, max_attempts=1)


def test_invalid_json_body_becomes_provider_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>proxy error page</html>")

    with pytest.raises(ProviderAPIError) as err:
        _call(handler)
    assert "invalid JSON" in str(err.value)


def test_transport_errors_are_retried_then_wrapped():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ReadError("conn reset")

    with pytest.raises(ProviderAPIError):
        _call(handler, max_attempts=3)
    assert len(calls) == 3  # retried, not failed on first raw error


def _made_once(status: int | None = None, error: type[Exception] | None = None) -> int:
    """How many times a request with ``once`` is sent when it is answered like this."""
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if error:
            raise error("no answer")
        return httpx.Response(status, headers={"retry-after": "0"})

    with pytest.raises(ProviderAPIError):
        _call(handler, once=True)
    return len(calls)


def test_what_may_have_been_done_is_not_sent_again():
    assert _made_once(error=httpx.ReadTimeout) == 1
    assert _made_once(error=httpx.ReadError) == 1
    assert _made_once(status=502) == _made_once(status=504) == 1


def test_what_surely_was_not_done_is_sent_again():
    assert _made_once(error=httpx.ConnectError) == 3
    assert _made_once(status=429) == 3


CREATES = {
    "mailbox": lambda http: MailcowClient(base_url="https://m.test", api_key="k", http_client=http, cache=TTLCache()).create_mailbox("a", "b.test", password="p"),
    "ai key": lambda http: OpenRouterClient(provisioning_key="k", http_client=http, cache=TTLCache()).create_key("a"),
    "bucket": lambda http: _r2(http).create_bucket("a"),
    "bucket key": lambda http: _r2(http).create_bucket_credentials("a", label="a"),
    "dns record": lambda http: _cloudflare(http).create_dns_record("z", "A", "a.test", "192.0.2.1"),
    "address": lambda http: _cloudflare(http).create_custom_hostname("z", "a.test"),
    "zone": lambda http: _cloudflare(http).create_zone("a.test", "acc"),
    "paid plan": lambda http: _cloudflare(http).set_zone_subscription("z", "pro"),
    "records from a file": lambda http: _cloudflare(http).import_dns_records("z", ""),
    "server": lambda http: HetznerClient(api_token="k", http_client=http, cache=TTLCache()).create_server(name="a", server_type="cx22", image="debian"),
    "error project": lambda http: GlitchtipClient(base_url="https://g.test", token="k", org="o", http_client=http, cache=TTLCache()).create_project(name="a", team_slug="t"),
}


def _r2(http) -> R2Client:
    return R2Client(api_token="k", account_id="acc", permission_group_id="g", http_client=http, cache=TTLCache())


def _cloudflare(http) -> CloudflareClient:
    return CloudflareClient(api_token="k", http_client=http, cache=TTLCache())


@pytest.mark.parametrize("what", CREATES)
def test_a_create_whose_answer_is_lost_is_not_repeated(what):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        raise httpx.ReadTimeout("slow")

    async def go():
        await CREATES[what](httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    with pytest.raises(ProviderAPIError):
        asyncio.run(go())
    assert len(calls) == 1


# ── Settings: blank optional int env vars must mean "unset", not crash ──────


def test_blank_int_settings_do_not_crash_boot():
    s = Settings(
        mail_default_relayhost_id="", registry_keep_images="", _env_file=None
    )
    assert s.mail_default_relayhost_id == 0
    assert s.registry_keep_images == 0
