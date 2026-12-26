"""What a person is asked before an AI app connects, and what happens when they say yes."""

from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
from plugin_people import seed_people, set_plugin
from sqlalchemy import func, select
from test_ai_app_clients import CHATGPT, CLAUDE, CLAUDE_CODE
from test_ai_app_connections import CHALLENGE, VERIFIER, connection, db
from test_ai_apps import ask
from test_ai_apps import connect as make_key

from app.config import get_settings
from app.models import ApiToken
from app.models.api_token import KIND_MCP
from app.modules.mcp import clients
from app.services.public_fetch import FetchRefused

AI_APPS = "/api/v1/console/ai-apps"
ELSEWHERE = {
    "client_id": "https://tools.example/app.json", "client_name": "Tools",
    "redirect_uris": ["https://answers.example/back?kept=1"],
}


@pytest.fixture
def people(client):
    return seed_people(client)


@pytest.fixture(autouse=True)
def outside(monkeypatch):
    """The console's address, and what the apps say about themselves."""
    monkeypatch.setattr(get_settings(), "console_url", "https://console.example")
    documents = {d["client_id"]: d for d in (CLAUDE, CLAUDE_CODE, CHATGPT, ELSEWHERE)}

    async def answer(url):
        if url not in documents:
            raise FetchRefused("It didn't answer in time.")
        return documents[url], httpx.Headers()

    monkeypatch.setattr(clients, "fetch_public_json", answer)
    clients._kept.clear()
    yield
    clients._kept.clear()


def query(app=CLAUDE, *, more="", **changes) -> str:
    """The address's own text. ``None`` leaves a parameter out, ``more`` goes behind."""
    fields = {
        "response_type": "code", "client_id": app["client_id"], "redirect_uri": app["redirect_uris"][0],
        "code_challenge": CHALLENGE, "code_challenge_method": "S256", "state": "s/1 &",
        "resource": f"{get_settings().base_url}/mcp", "scope": "tetra:read",
    } | changes
    return urlencode({k: v for k, v in fields.items() if v is not None}) + more


def look(client, headers, text):
    return client.get(f"{AI_APPS}/request?{text}", headers=headers)


def approve(client, headers, text, **changes):
    asked = look(client, headers, text)
    me = asked.json()["person"]["id"] if asked.status_code == 200 else ""
    body = {"query": text, "personId": me, "name": "Claude", "may": "look"} | changes
    return client.post(f"{AI_APPS}/approve", headers=headers, json=body)


def parts(address: str) -> tuple[str, dict[str, str]]:
    split = urlsplit(address)
    return f"{split.scheme}://{split.netloc}{split.path}", {k: v[0] for k, v in parse_qs(split.query).items()}


def count() -> int:
    return db(lambda s: s.scalar(select(func.count()).select_from(ApiToken).where(ApiToken.kind == KIND_MCP)))


# ── What the screen shows ──────────────────────────────────────────────────


@pytest.mark.parametrize(("app", "changes", "host", "goes_to", "local"), [
    (CLAUDE, {}, "claude.ai", None, False),
    (CLAUDE, {"resource": None}, "claude.ai", None, False),
    (CLAUDE, {"resource": "", "response_mode": ""}, "claude.ai", None, False),
    (CLAUDE, {"resource": "HTTP://TESTSERVER/mcp"}, "claude.ai", None, False),
    (CLAUDE_CODE, {"redirect_uri": "http://localhost:4312/callback"}, "claude.ai", "localhost", True),
    (CHATGPT, {}, "chatgpt.com", None, False),
    (ELSEWHERE, {}, "tools.example", "answers.example", False),
])
def test_what_the_screen_needs(client, people, monkeypatch, app, changes, host, goes_to, local):
    monkeypatch.setattr(get_settings(), "base_url", "http://testserver")
    answer = look(client, people.owner, query(app, **changes))
    assert answer.status_code == 200, answer.text
    shown = answer.json()
    assert shown.pop("cancel")
    person = shown.pop("person")
    assert (person["email"], person["team"]) == ("owner@acme.example", "Acme") and person["id"]
    assert shown == {
        "app": app["client_name"], "host": host, "goesTo": goes_to, "local": local,
        "name": app["client_name"], "may": ["look", "change"], "problem": None,
    }


@pytest.mark.parametrize("scope", [None, "", "tetra:write", "openid email offline_access", "everything"])
def test_what_the_app_asks_for_decides_nothing(client, people, scope):
    text = query(scope=scope)
    shown = look(client, people.owner, text).json()
    assert shown["problem"] is None and shown["may"] == ["look", "change"]
    approved = approve(client, people.owner, text)
    assert _redeem(client, approved.json()["address"])["scope"] == "tetra:read"


def _redeem(client, address, app=CLAUDE) -> dict:
    answer = client.post("/oauth/token", data={
        "grant_type": "authorization_code", "code": parts(address)[1]["code"], "code_verifier": VERIFIER,
        "client_id": app["client_id"],
    })
    assert answer.status_code == 200, answer.text
    return answer.json()


@pytest.mark.parametrize(("changes", "more", "said"), [
    ({"client_id": "https://unknown.example/app.json"}, "", "in time"),
    ({"client_id": None}, "", "which app"),
    ({"client_id": ""}, "", "which app"),
    ({}, "&client_id=https%3A%2F%2Fevil.example%2F", "which app"),
    ({"client_id": "https://claude.ai/" + "x" * 500}, "", "which app"),
    ({"redirect_uri": None}, "", "address"),
    ({"redirect_uri": "https://evil.example/"}, "", "address"),
    ({"redirect_uri": "javascript:alert(1)"}, "", "address"),
    ({}, "&redirect_uri=https%3A%2F%2Fevil.example%2F", "address"),
])
def test_unverified_apps_go_nowhere(client, people, changes, more, said):
    text = query(more=more, **changes)
    for answer in (look(client, people.owner, text), approve(client, people.owner, text)):
        assert answer.status_code in (400, 409) and "evil.example" not in answer.text
    detail = look(client, people.owner, text).json()["detail"]
    assert said in detail and "://" not in detail
    assert count() == 0


@pytest.mark.parametrize(("changes", "more", "error"), [
    ({"response_type": "token"}, "", "unsupported_response_type"),
    ({"response_type": None}, "", "invalid_request"),
    ({"code_challenge": None}, "", "invalid_request"),
    ({"code_challenge": "short"}, "", "invalid_request"),
    ({"code_challenge_method": "plain"}, "", "invalid_request"),
    ({"code_challenge_method": None}, "", "invalid_request"),
    ({"resource": "https://other.example/mcp"}, "", "invalid_target"),
    ({"response_mode": "form_post"}, "", "invalid_request"),
    ({}, "&scope=x", "invalid_request"),
    ({}, "&code_challenge=x", "invalid_request"),
])
def test_other_mistakes_come_with_a_way_back(client, people, changes, more, error):
    text = query(more=more, **changes)
    shown = look(client, people.owner, text)
    assert shown.status_code == 200 and shown.json()["problem"]
    back, told = parts(shown.json()["cancel"])
    assert back == CLAUDE["redirect_uris"][0]
    assert (told["error"], told["state"], told["iss"]) == (error, "s/1 &", get_settings().base_url)
    assert approve(client, people.owner, text).status_code == 400
    assert count() == 0


def test_cancel_is_access_denied(client, people):
    cancel = look(client, people.owner, query()).json()["cancel"]
    assert parts(cancel) == (
        CLAUDE["redirect_uris"][0], {"error": "access_denied", "state": "s/1 &", "iss": get_settings().base_url},
    )
    assert "state" not in parts(look(client, people.owner, query(state=None)).json()["cancel"])[1]
    for text in (query(ELSEWHERE), query(ELSEWHERE, response_type="token")):
        assert parts(look(client, people.owner, text).json()["cancel"])[1]["kept"] == "1"


# ── Yes ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("may", "scope", "written"), [
    ("look", "tetra:read", "only looks"), ("change", "tetra:read tetra:write", "may change"),
])
def test_approve(client, people, may, scope, written):
    answer = approve(client, people.owner, query(ELSEWHERE), name="  My \n tools ", may=may)
    assert answer.status_code == 200, answer.text
    back, told = parts(answer.json()["address"])
    assert back == "https://answers.example/back" and set(told) == {"kept", "code", "state", "iss"}
    assert (told["state"], told["iss"]) == ("s/1 &", get_settings().base_url)
    given = _redeem(client, answer.json()["address"], ELSEWHERE)
    assert given["scope"] == scope and ask(client, given["access_token"]).status_code == 200
    listed = client.get(AI_APPS, headers=people.owner).json()
    assert listed["signIn"] is True
    assert [(k["name"], k["host"], k["changes"]) for k in listed["keys"]] == [
        ("My tools", "tools.example", may == "change")
    ]
    event = client.get("/api/v1/console/activity?action=mcp.connect", headers=people.owner).json()["events"][0]
    assert event["target"] == "My tools"
    assert written in event["details"] and "tools.example" in event["details"]


def test_approve_checks_everything_again(client, people):
    seen = look(client, people.owner, query()).json()["person"]["id"]
    body = {"personId": seen, "name": "Claude", "may": "look"}
    for text in (query(redirect_uri="https://evil.example/"), query(client_id="https://evil.example/a"), "", "%ff"):
        answer = client.post(f"{AI_APPS}/approve", headers=people.owner, json=body | {"query": text})
        assert answer.status_code == 400 and "address" not in answer.json()
    assert count() == 0


def test_only_a_signed_in_person_approves(client, people):
    token = client.post("/api/v1/account/tokens", headers=people.owner, json={"name": "ci"}).json()["token"]
    api_key = {"Authorization": f"Bearer {token}"}
    ai_app = make_key(client, api_key, "Made by the CLI", changes=True)["secret"]
    for headers, status in ((api_key, 403), ({}, 401), ({"Authorization": f"Bearer {ai_app}"}, 401)):
        assert look(client, headers, query()).status_code == status
        body = {"query": query(), "personId": "x", "name": "Claude", "may": "look"}
        assert client.post(f"{AI_APPS}/approve", headers=headers, json=body).status_code == status
    other = look(client, people.admin, query()).json()["person"]["id"]
    refused = approve(client, people.owner, query(), personId=other)
    assert refused.status_code == 409
    assert refused.json()["detail"] == "You are signed in as somebody else now. Reload the page."
    assert count() == 1


def test_the_team_can_allow_only_looking(client, people):
    set_plugin("acme", "mcp", changes="no")
    assert look(client, people.owner, query()).json()["may"] == ["look"]
    refused = approve(client, people.owner, query(), may="change")
    assert (refused.status_code, refused.json()["detail"]) == (409, "Your team lets AI apps only look.")
    for unknown in ("ask", "full", None):
        assert approve(client, people.owner, query(), may=unknown).status_code == 422
    assert approve(client, people.owner, query()).status_code == 200


def test_names(client, people):
    make_key(client, people.owner, "Claude")
    assert look(client, people.owner, query()).json()["name"] == "Claude 2"
    assert approve(client, people.owner, query(), name="claude").status_code == 409
    for name in (" ", "x" * 61):
        assert approve(client, people.owner, query(), name=name).status_code == 422
    assert approve(client, people.owner, query(), name="Claude 2").status_code == 200
    assert approve(client, people.owner, query(), name="Claude 2").status_code == 409
    assert look(client, people.admin, query()).json()["name"] == "Claude"
    twice = client.post(AI_APPS, headers=people.owner, json={"name": "Claude 2", "changes": False, "days": 90})
    assert twice.status_code == 409


def test_without_a_console_address(client, people, monkeypatch):
    monkeypatch.setattr(get_settings(), "console_url", "")
    listed = client.get(AI_APPS, headers=people.owner).json()
    assert listed["signIn"] is False
    assert look(client, people.owner, query()).status_code == 404
    assert approve(client, people.owner, query()).status_code == 404
    make_key(client, people.owner)
    assert client.get(AI_APPS, headers=people.owner).json()["keys"][0]["host"] is None


def test_the_connection_remembers_its_app(client, people):
    set_plugin("acme", "mcp", changes="yes")
    assert approve(client, people.owner, query()).status_code == 200
    assert connection().client_id == CLAUDE["client_id"]
