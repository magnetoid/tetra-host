"""What an AI app says about itself, and how the panel asks for it."""

import asyncio
import json
import time

import httpx
import pytest

from app.modules.mcp import clients
from app.modules.mcp.clients import AiAppClient, NotVerified, describe, redirect_allowed
from app.rate_limit import InMemoryRateLimiter
from app.services import public_fetch
from app.services.public_fetch import FetchRefused, fetch_public_json

PUBLIC = "93.184.215.14"
ADDRESS = "https://a.example/app.json"

CLAUDE = {
    "client_id": "https://claude.ai/oauth/mcp-oauth-client-metadata", "client_name": "Claude",
    "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"], "token_endpoint_auth_method": "none",
}
CLAUDE_CODE = {
    "client_id": "https://claude.ai/oauth/claude-code-client-metadata", "client_name": "Claude Code",
    "redirect_uris": ["http://localhost/callback", "http://127.0.0.1/callback"],
    "token_endpoint_auth_method": "none",
}
CHATGPT = {
    "client_id": "https://chatgpt.com/oauth/client.json", "client_name": "ChatGPT",
    "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
    "token_endpoint_auth_method": "private_key_jwt",
    "token_endpoint_auth_methods_supported": ["none", "private_key_jwt"],
}


def at(*addresses):
    async def resolve(host: str) -> list[str]:
        return list(addresses)

    return resolve


def answering(content=b"{}", status=200, **headers):
    headers = {"content-type": "application/json"} | {k.replace("_", "-"): v for k, v in headers.items()}
    # As a stream, like an answer from the network: ``content`` would count as read already.
    return httpx.MockTransport(
        lambda request: httpx.Response(status, stream=httpx.ByteStream(content), headers=headers)
    )


def fetch(url=ADDRESS, resolve=None, transport=None):
    return asyncio.run(
        fetch_public_json(url, resolve=resolve or at(PUBLIC), transport=transport or answering())
    )


# ── Asking ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("url", [
    "http://a.example/x", "https://a.example:8443/x", "https://u:p@a.example/x", "https://a.example",
    "https://a.example/x#y", "https://a.example/../x", "https://a.example/%2e%2E/x",
    "https://127.0.0.1/x", "https://0x7f.1/x", "https://[::1]/x", "https://localhost/x",
    "https://ä.example/x", "https://a.example/x y", "https://a.example\\@b.example/x",
    "https://a.example/x\n", "", "a.example/x",
])
def test_only_public_https_addresses(url):
    with pytest.raises(FetchRefused):
        fetch(url)


@pytest.mark.parametrize("address", [
    "10.0.0.1", "127.0.0.1", "169.254.169.254", "100.64.0.1", "224.0.0.1", "0.0.0.0",
])
def test_private_addresses_are_refused(address):
    for found in ([address], [PUBLIC, address]):
        with pytest.raises(FetchRefused):
            fetch(resolve=at(*found))


def test_a_name_without_an_address_is_refused():
    async def nowhere(host):
        raise OSError("no such host")

    for resolve in (at(), nowhere):
        with pytest.raises(FetchRefused):
            fetch(resolve=resolve)


def test_the_checked_address_is_the_one_used():
    seen = []

    def answer(request):
        seen.append(request)
        headers = {"content-type": "application/json"}
        return httpx.Response(200, stream=httpx.ByteStream(b'{"a": 1}'), headers=headers)

    found, headers = fetch("https://A.example/app.json?x=1", transport=httpx.MockTransport(answer))
    assert found == {"a": 1} and headers["content-type"] == "application/json"
    assert str(seen[0].url) == f"https://{PUBLIC}/app.json?x=1"
    assert seen[0].headers["host"] == "a.example"
    assert seen[0].extensions["sni_hostname"] == "a.example"


@pytest.mark.parametrize("transport", [
    answering(status=302, location="https://b.example/x"),
    answering(status=404),
    answering(json.dumps({"a": "x" * 10_233}).encode()),
    answering(content_type="text/html"),
    answering(b"[]"),
    answering(b"{"),
    answering(b"\xff"),
    answering(content_encoding="gzip"),
])
def test_redirects_big_and_other_answers_are_refused(transport):
    with pytest.raises(FetchRefused):
        fetch(transport=transport)


@pytest.mark.parametrize("kind", ["application/json; charset=utf-8", "application/client+json"])
def test_other_words_for_json_are_fine(kind):
    big = json.dumps({"a": "x" * 10_231}).encode()
    assert len(big) == 10_240
    assert fetch(transport=answering(big, content_type=kind))[0]["a"]


class _Drops(httpx.AsyncByteStream):
    async def __aiter__(self):
        while True:
            yield b" "
            await asyncio.sleep(0.01)


async def _never(*_):
    await asyncio.sleep(60)


@pytest.mark.parametrize(("resolve", "transport"), [
    (_never, None),
    (None, httpx.MockTransport(_never)),
    (None, httpx.MockTransport(
        lambda request: httpx.Response(200, stream=_Drops(), headers={"content-type": "application/json"})
    )),
])
def test_a_slow_answer_ends(monkeypatch, resolve, transport):
    assert public_fetch.LONGEST_SECONDS == 5
    monkeypatch.setattr(public_fetch, "LONGEST_SECONDS", 0.2)
    began = time.monotonic()
    with pytest.raises(FetchRefused):
        fetch(resolve=resolve, transport=transport)
    assert time.monotonic() - began < 1


# ── What it says ───────────────────────────────────────────────────────────


@pytest.fixture
def says(monkeypatch):
    """The documents that addresses answer with, and how often each was asked."""
    clients._kept.clear()
    documents, headers, asked = {}, {}, []

    async def answer(url):
        asked.append(url)
        if url not in documents:
            raise FetchRefused("No answer.")
        return documents[url], httpx.Headers(headers)

    monkeypatch.setattr(clients, "fetch_public_json", answer)

    def tell(document, at=None, **more):
        documents[at or document["client_id"]] = document
        headers.update({k.replace("_", "-"): v for k, v in more.items()})
        return asked

    yield tell
    clients._kept.clear()


def look(client_id, person="p1", limiter=None) -> AiAppClient:
    return asyncio.run(describe(client_id, person, limiter or InMemoryRateLimiter()))


def test_client_id_must_match_exactly(says):
    says(CLAUDE)
    found = look(CLAUDE["client_id"])
    assert (found.name, found.host) == ("Claude", "claude.ai")
    says(CLAUDE, at="https://evil.example/app.json")
    with pytest.raises(NotVerified):
        look("https://evil.example/app.json")


@pytest.mark.parametrize("change", [
    {"client_name": None}, {"client_name": 5}, {"client_name": ""}, {"redirect_uris": None}, {"redirect_uris": []},
    {"redirect_uris": "https://a.example/"}, {"redirect_uris": [5]},
])
def test_required_fields(says, change):
    says(CLAUDE | change)
    with pytest.raises(NotVerified):
        look(CLAUDE["client_id"])


@pytest.mark.parametrize(("name", "shown"), [
    ("Cl\u202eaude\n", "Claude"), ("  My \t app ", "My app"), ("x" * 90, "x" * 60), ("\u200b\u202e", "claude.ai"),
    # Letters that look like nothing, and names that could pass for the address beside them.
    ("\u3164", "claude.ai"), ("\u2800 \u115f", "claude.ai"), ("--", "claude.ai"), ("ChatGPT chatgpt.com", "claude.ai"),
    ("chatgpt\uff0ecom", "claude.ai"), ("chatgpt\u3002com", "claude.ai"), ("by claude.ai", "by claude.ai"),
    ("Claude 4.5", "Claude 4.5"), ("Приложение", "Приложение"),
])
def test_control_characters_leave_the_name(says, name, shown):
    says(CLAUDE | {"client_name": name})
    assert look(CLAUDE["client_id"]).name == shown


@pytest.mark.parametrize(("single", "several", "fine"), [
    ("none", None, True), (None, None, True), ("private_key_jwt", ["none", "private_key_jwt"], True),
    ("private_key_jwt", None, False), ("client_secret_basic", None, False),
    ("none", ["private_key_jwt"], False),
])
def test_only_apps_that_may_come_without_a_key(says, single, several, fine):
    document = {k: v for k, v in CLAUDE.items() if k != "token_endpoint_auth_method"}
    document |= {"token_endpoint_auth_method": single} if single else {}
    document |= {"token_endpoint_auth_methods_supported": several} if several else {}
    says(document)
    if fine:
        assert look(CLAUDE["client_id"]).name == "Claude"
        return
    with pytest.raises(NotVerified, match="signs its requests with a key"):
        look(CLAUDE["client_id"])


def test_an_app_that_does_not_answer_is_not_verified(says):
    with pytest.raises(NotVerified):
        look("https://a.example/app.json")


@pytest.mark.parametrize(("document", "address", "fine"), [
    (CLAUDE, "https://claude.ai/api/mcp/auth_callback", True),
    (CLAUDE, "https://claude.ai/api/mcp/auth_callback/", False),
    (CLAUDE, "https://claude.ai/api/mcp/auth_callback?x=1", False),
    (CLAUDE, "http://claude.ai/api/mcp/auth_callback", False),
    (CLAUDE, "https://claude.ai:444/api/mcp/auth_callback", False),
    (CLAUDE, "", False),
    (CHATGPT, "https://chatgpt.com/connector_platform_oauth_redirect", True),
    (CLAUDE_CODE, "http://localhost:53111/callback", True),
    (CLAUDE_CODE, "http://127.0.0.1:1/callback", True),
    (CLAUDE_CODE, "http://localhost/callback", True),
    (CLAUDE_CODE, "http://localhost:1/other", False),
    (CLAUDE_CODE, "http://localhost:1/callback?x=1", False),
    (CLAUDE_CODE, "http://localhost:x/callback", False),
    (CLAUDE_CODE, "http://localhost:1@evil.example/callback", False),
    (CLAUDE_CODE, "http://[::1]:1/callback", False),
    (CLAUDE_CODE, "https://localhost:1/callback", False),
])
def test_redirects(document, address, fine):
    client = AiAppClient(document["client_id"], document["client_name"], "h", tuple(document["redirect_uris"]))
    assert redirect_allowed(client, address) is fine


@pytest.mark.parametrize("address", [
    "javascript:alert(1)", "http://evil.example/", "data:text/html,x", "https://a.example/#x", "https:///x",
    "https://u:p@a.example/", "https://a.example/\n", "https://a.example\\x", "//a.example/", "claude://x",
])
def test_some_addresses_never_work_even_if_listed(address):
    assert redirect_allowed(AiAppClient("https://a.example/app", "A", "a.example", (address,)), address) is False


@pytest.mark.parametrize(("header", "seconds"), [
    ("max-age=10", 300), ("max-age=999999", 86400), ("public, max-age=600", 600), ("no-store", 300),
    ("max-age=x", 300), (None, 300),
])
def test_kept_as_long_as_the_headers_say(says, monkeypatch, header, seconds):
    asked = says(CLAUDE, **({"cache_control": header} if header else {}))
    now = [1000.0]
    monkeypatch.setattr(clients, "_now", lambda: now[0])
    look(CLAUDE["client_id"])
    now[0] += seconds - 1
    look(CLAUDE["client_id"])
    assert len(asked) == 1
    now[0] += 2
    look(CLAUDE["client_id"])
    assert len(asked) == 2


def test_a_failure_is_not_kept(says):
    with pytest.raises(NotVerified):
        look(CLAUDE["client_id"])
    says(CLAUDE)
    assert look(CLAUDE["client_id"]).name == "Claude"


def test_not_more_than_200_are_kept(says):
    for n in range(201):
        address = f"https://a.example/{n}"
        says(CLAUDE | {"client_id": address})
        look(address, person=f"p{n}")
    assert len(clients._kept) == 200 and "https://a.example/0" not in clients._kept


def test_ten_fetches_in_five_minutes_for_each_person(says):
    limiter = InMemoryRateLimiter()
    for n in range(11):
        says(CLAUDE | {"client_id": f"https://a.example/{n}"})
    for n in range(10):
        look(f"https://a.example/{n}", limiter=limiter)
    look("https://a.example/0", limiter=limiter)
    with pytest.raises(NotVerified, match="few minutes"):
        look("https://a.example/10", limiter=limiter)
    look("https://a.example/10", person="p2", limiter=limiter)
