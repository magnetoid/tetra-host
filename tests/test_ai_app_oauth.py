"""The addresses that AI apps sign in at, and what `/mcp` answers to those that did."""

import pytest
from plugin_people import seed_people, set_plugin
from sqlalchemy import select
from test_ai_app_connections import APP, BACK, VERIFIER, change, connection, db, start
from test_ai_apps import app_of_acme, ask, call, restarts
from test_ai_apps import connect as make_key

from app.config import get_settings
from app.models import ApiToken, AuditEvent, PluginSwitch
from app.models.api_token import KIND_MCP

CONSOLE = "https://console.example"
RESOURCE = "/.well-known/oauth-protected-resource"
SERVER = "/.well-known/oauth-authorization-server"
BOTH = "tetra:read tetra:write"


@pytest.fixture
def people(client):
    return seed_people(client)


@pytest.fixture(autouse=True)
def console(monkeypatch):
    monkeypatch.setattr(get_settings(), "console_url", CONSOLE)


def base() -> str:
    return get_settings().base_url


def fetch(client, code, /, **changes):
    """Changes a code for tokens. ``None`` leaves a field out."""
    fields = {
        "grant_type": "authorization_code", "code": code, "code_verifier": VERIFIER, "client_id": APP,
        "redirect_uri": BACK, "resource": f"{base()}/mcp",
    } | changes
    return client.post("/oauth/token", data={k: v for k, v in fields.items() if v is not None})


def renew(client, token, **changes):
    fields = {"grant_type": "refresh_token", "refresh_token": token, "client_id": APP} | changes
    return client.post("/oauth/token", data=fields)


def signed_in(client, scope="full", name="Claude") -> dict:
    answer = fetch(client, start(name, scope))
    assert answer.status_code == 200, answer.text
    return answer.json()


def wrong(answer, error, status=400):
    assert answer.status_code == status, answer.text
    assert answer.json()["error"] == error and answer.json()["error_description"]
    assert answer.headers["cache-control"] == "no-store"


def test_what_the_server_says_about_itself(client):
    for address in (RESOURCE, f"{RESOURCE}/mcp"):
        assert client.get(address).json() == {
            "resource": f"{base()}/mcp",
            "authorization_servers": [base()],
            "scopes_supported": ["tetra:read", "tetra:write"],
            "bearer_methods_supported": ["header"],
            "resource_name": "Tetra",
        }
    assert client.get(SERVER).json() == {
        "issuer": base(),
        "authorization_endpoint": f"{CONSOLE}/connect",
        "token_endpoint": f"{base()}/oauth/token",
        "revocation_endpoint": f"{base()}/oauth/revoke",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": ["tetra:read", "tetra:write", "offline_access"],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


def test_without_a_console_address_only_keys_work(client, people, monkeypatch):
    monkeypatch.setattr(get_settings(), "console_url", "")
    for address in (RESOURCE, f"{RESOURCE}/mcp", SERVER):
        assert client.get(address).status_code == 404
    for address in ("/oauth/token", "/oauth/revoke"):
        assert client.post(address, data={"token": "x"}).status_code == 404
    refused = client.post("/mcp", json={})
    assert (refused.status_code, refused.headers["www-authenticate"]) == (401, "Bearer")
    assert ask(client, make_key(client, people.owner)["secret"]).status_code == 200


def test_401_says_where_to_sign_in(client):
    where = f'Bearer resource_metadata="{base()}{RESOURCE}/mcp", scope="{BOTH}"'
    assert client.post("/mcp", json={}).headers["www-authenticate"] == where
    for secret in ("tetra_nonsense", "tetra_access_nonsense"):
        refused = ask(client, secret)
        assert refused.status_code == 401
        assert refused.headers["www-authenticate"] == f'{where}, error="invalid_token"'


@pytest.mark.parametrize("left_out", [None, "redirect_uri", "resource"])
def test_token_answers(client, people, left_out):
    answer = fetch(client, start(), **({left_out: None} if left_out else {}))
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    given = answer.json()
    assert set(given) == {"access_token", "token_type", "expires_in", "refresh_token", "scope"}
    assert (given["token_type"], given["expires_in"], given["scope"]) == ("Bearer", 3600, BOTH)
    next_pair = renew(client, given["refresh_token"], resource=f"{base()}/mcp")
    assert next_pair.status_code == 200 and next_pair.json()["access_token"] != given["access_token"]


@pytest.mark.parametrize("capitals", ["server", "app"])
def test_the_host_may_be_written_in_capitals(client, people, monkeypatch, capitals):
    monkeypatch.setattr(get_settings(), "base_url", "https://Panel.example" if capitals == "server" else "https://panel.example")
    sent = "https://panel.example/mcp" if capitals == "server" else "HTTPS://PANEL.example/mcp"
    assert fetch(client, start(), resource=sent).status_code == 200
    wrong(fetch(client, start("Two"), resource="https://panel.example/other"), "invalid_target")


def _events(action) -> list[AuditEvent]:
    return db(lambda s: s.scalars(select(AuditEvent).where(AuditEvent.action == action))).all()


def test_what_the_token_address_refuses(client, people):
    code = start()
    for missing in ("grant_type", "code", "code_verifier", "client_id"):
        wrong(fetch(client, code, **{missing: None}), "invalid_request")
        wrong(fetch(client, code, **{missing: ""}), "invalid_request")
    wrong(fetch(client, code, grant_type="password"), "unsupported_grant_type")
    wrong(fetch(client, code, resource="https://other.example/mcp"), "invalid_target")
    wrong(fetch(client, code, code_verifier="w" * 43), "invalid_grant")
    wrong(fetch(client, "tetra_code_nonsense"), "invalid_grant")
    wrong(renew(client, "tetra_refresh_nonsense"), "invalid_grant")
    wrong(renew(client, ""), "invalid_request")
    wrong(client.post("/oauth/token", json={"grant_type": "authorization_code"}), "invalid_request")
    form = {"content-type": "application/x-www-form-urlencoded"}
    twice = f"grant_type=authorization_code&code={code}&code={code}&client_id=a&code_verifier=b"
    for body in (twice, "%ff=%ff", b"\xff", "&".join(f"a{n}=1" for n in range(500))):
        wrong(client.post("/oauth/token", content=body, headers=form), "invalid_request")
    assert fetch(client, code).status_code == 200


def test_switched_off_for_now_is_no_refusal(client, people):
    given = signed_in(client)

    async def off(session):
        session.add(PluginSwitch(tenant_id="", plugin_key="mcp", enabled=False))

    db(off)
    answer = renew(client, given["refresh_token"])
    wrong(answer, "temporarily_unavailable", 503)
    assert answer.headers["retry-after"] == "300"
    change(PluginSwitch, PluginSwitch.plugin_key == "mcp", enabled=True)
    assert renew(client, given["refresh_token"]).status_code == 200


def test_a_cross_site_header_does_not_stop_the_token_address(client, people):
    from_elsewhere = {"sec-fetch-site": "cross-site", "origin": "https://claude.ai"}
    for address, status in (("/oauth/token", 400), ("/oauth/revoke", 200), ("/oauth/tokens", 403)):
        assert client.post(address, data={"a": "b"}, headers=from_elsewhere).status_code == status


@pytest.mark.parametrize("what", ["code", "refresh token"])
def test_a_reused_secret_ends_the_connection_over_http(client, people, what):
    code = start()
    given = fetch(client, code).json()
    if what == "code":
        again = fetch(client, code)
    else:
        latest = renew(client, given["refresh_token"]).json()
        assert ask(client, latest["access_token"]).status_code == 200
        given, again = latest, renew(client, given["refresh_token"])
    wrong(again, "invalid_grant")
    refused = ask(client, given["access_token"])
    assert refused.status_code == 401 and "Connect the app again" in refused.text
    wrong(renew(client, given["refresh_token"]), "invalid_grant")
    wrong(fetch(client, code), "invalid_grant")
    # Written once, so that a thief can't fill the record.
    (event,) = _events("mcp.ended")
    assert (event.target, event.actor_email) == ("Claude", "owner@acme.example")
    assert event.details == "An old code or token was used again"


RESTART = {"project": "acme-web", "confirm": True}


def test_a_change_asks_for_more_scope(client, people, monkeypatch):
    done = restarts(monkeypatch)
    app_of_acme(client, people)
    given = signed_in(client, "read")
    assert given["scope"] == "tetra:read"
    params = {"name": "restart_app", "arguments": RESTART}
    refused = ask(client, given["access_token"], "tools/call", params)
    assert refused.status_code == 403
    assert refused.headers["www-authenticate"] == (
        f'Bearer error="insufficient_scope", scope="{BOTH}", '
        f'resource_metadata="{base()}{RESOURCE}/mcp", error_description="This connection may only look."'
    )
    assert call(client, given["access_token"], "list_teams")[0]
    # Signing in again wouldn't help here, so the app isn't told to.
    set_plugin("acme", "mcp", changes="no")
    worked, said = call(client, given["access_token"], "restart_app", **RESTART)
    assert not worked and "only look" in said
    set_plugin("acme", "mcp", changes="yes")
    key = make_key(client, people.owner, "By hand")["secret"]
    worked, said = call(client, key, "restart_app", **RESTART)
    assert not worked and "only look" in said
    assert done == []


def test_revoke_always_answers_200(client, people):
    given = signed_in(client)
    for fields in ({}, {"token": "nonsense"}, {"token": given["access_token"], "client_id": "https://evil.example/a"}):
        assert client.post("/oauth/revoke", data=fields).status_code == 200
    assert ask(client, given["access_token"]).status_code == 200
    assert client.post("/oauth/revoke", data={"token": given["refresh_token"], "client_id": APP}).status_code == 200
    assert ask(client, given["access_token"]).status_code == 401
    (event,) = _events("mcp.disconnect")
    assert (event.target, event.details) == ("Claude", "by the app")


@pytest.mark.parametrize("scope", ["read", "full", "ask"])
def test_a_connection_works_like_a_key(client, people, monkeypatch, scope):
    restarts(monkeypatch)
    app_of_acme(client, people)
    given = signed_in(client)
    secret = given["access_token"]
    change(ApiToken, ApiToken.kind == KIND_MCP, scope=scope)
    tools = {t["name"] for t in ask(client, secret).json()["result"]["tools"]}
    assert "list_teams" in tools and ("restart_app" in tools) == (scope == "full")
    if scope == "full":
        worked, said = call(client, secret, "restart_app", **RESTART)
        assert worked, said
        events = client.get("/api/v1/console/activity?action=app.restart", headers=people.owner).json()
        assert [e["through"] for e in events["events"]] == ["Claude"]
    for token in (secret, given["refresh_token"]):
        as_key = {"Authorization": f"Bearer {token}"}
        assert client.get("/api/v1/auth/me", headers=as_key).status_code == 401
    assert ask(client, given["refresh_token"]).status_code == 401


def test_one_limit_for_the_connection(client, people, monkeypatch):
    given = signed_in(client)
    monkeypatch.setattr(get_settings(), "api_rate_limit_per_minute", 3)
    left = [ask(client, given["access_token"]).headers["x-ratelimit-remaining"] for _ in range(2)]
    after = renew(client, given["refresh_token"]).json()["access_token"]
    left.append(ask(client, after).headers["x-ratelimit-remaining"])
    assert left == ["2", "1", "0"]
    assert ask(client, after).status_code == 429
    assert connection().last_used_at is not None
