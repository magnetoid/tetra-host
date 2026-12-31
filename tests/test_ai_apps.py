"""AI apps: each person's own keys, the address `/mcp`, and what an AI may do there."""

import asyncio
import contextlib
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import databases
import pytest
from fastapi import HTTPException
from plugin_people import seed_people, team_id
from sqlalchemy import select, update

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AdminUser,
    ApiToken,
    Deployment,
    PluginSwitch,
    Tenant,
    TenantResource,
    WorkspaceProject,
)
from app.models.audit import AuditEvent, through
from app.modules.mcp import address
from app.modules.mcp.address import _address_inside
from app.services.build_diagnostics import anthropic_diagnoser
from app.services.builder import Read
from app.services.docker_engine import DockerEngine
from app.services.error_diagnostics import anthropic_error_diagnoser
from tetra_cli.tools import TOOLS

KEYS = "/api/v1/console/ai-apps"


@pytest.fixture
def people(client):
    return seed_people(client)


def connect(client, headers, name="Claude", *, changes=False, days=90) -> dict:
    answer = client.post(KEYS, headers=headers, json={"name": name, "changes": changes, "days": days})
    assert answer.status_code == 201, answer.text
    return answer.json()


def ask(client, secret, method="tools/list", params=None, **headers):
    message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", json=message, headers={"Authorization": f"Bearer {secret}", **headers})


def call(client, secret, tool, **arguments) -> tuple[bool, str]:
    """Whether the tool worked, and what it said."""
    answer = ask(client, secret, "tools/call", {"name": tool, "arguments": arguments})
    assert answer.status_code == 200, answer.text
    result = answer.json()["result"]
    return not result["isError"], result["content"][0]["text"]


def in_database(work):
    async def run():
        async with session_scope() as session:
            return await work(session)

    return asyncio.run(run())


def change(model, where, **values) -> None:
    async def work(session):
        await session.execute(update(model).where(where).values(**values))

    in_database(work)


# ── The keys ───────────────────────────────────────────────────────────────


def test_a_key_is_shown_once_and_only_its_hash_is_kept(client, people):
    made = connect(client, people.owner, "  Claude on  my laptop ")
    assert made["name"] == "Claude on my laptop"
    assert made["changes"] is False
    listed = client.get(KEYS, headers=people.owner).json()
    assert listed["address"] == f"{get_settings().base_url}/mcp"
    assert [key["name"] for key in listed["keys"]] == ["Claude on my laptop"]
    assert "secret" not in listed["keys"][0]
    assert listed["keys"][0]["lastUsedAt"] is None
    row = in_database(lambda s: s.scalar(select(ApiToken).where(ApiToken.id == made["id"])))
    assert made["secret"] not in (row.token_hash, row.prefix)


def test_a_person_sees_and_disconnects_only_their_own(client, people):
    made = connect(client, people.owner)
    assert client.get(KEYS, headers=people.admin).json()["keys"] == []
    assert client.delete(f"{KEYS}/{made['id']}", headers=people.admin).status_code == 404
    assert client.delete(f"{KEYS}/{made['id']}", headers=people.owner).status_code == 200
    assert ask(client, made["secret"]).status_code == 401
    assert client.get(KEYS, headers=people.owner).json()["keys"] == []


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"name": " ", "changes": False, "days": 90}, 422),
        ({"name": "x" * 61, "changes": False, "days": 90}, 422),
        ({"name": "Claude", "changes": False, "days": 0}, 422),
        ({"name": "Claude", "changes": False, "days": 3650}, 422),
        ({"name": "Claude", "changes": False}, 422),
    ],
)
def test_a_key_needs_a_name_and_an_end(client, people, body, status):
    assert client.post(KEYS, headers=people.owner, json=body).status_code == status


def test_two_ai_apps_of_one_person_need_different_names(client, people):
    first = connect(client, people.owner)
    again = client.post(
        KEYS, headers=people.owner, json={"name": "claude", "changes": False, "days": 90}
    )
    assert again.status_code == 409
    connect(client, people.admin)
    client.delete(f"{KEYS}/{first['id']}", headers=people.owner)
    connect(client, people.owner)


def test_a_key_that_ran_out_is_shown_and_can_be_replaced(client, people):
    old = connect(client, people.owner)
    change(ApiToken, ApiToken.id == old["id"], expires_at=datetime.now(UTC) - timedelta(days=1))
    assert [k["expired"] for k in client.get(KEYS, headers=people.owner).json()["keys"]] == [True]
    new = connect(client, people.owner)
    listed = client.get(KEYS, headers=people.owner).json()["keys"]
    assert [(k["id"], k["expired"]) for k in listed] == [(new["id"], False)]
    assert ask(client, old["secret"]).status_code == 401


def test_a_key_that_ran_out_can_be_disconnected(client, people):
    made = connect(client, people.owner)
    change(ApiToken, ApiToken.id == made["id"], expires_at=datetime.now(UTC) - timedelta(days=1))
    assert client.delete(f"{KEYS}/{made['id']}", headers=people.owner).status_code == 200
    assert client.get(KEYS, headers=people.owner).json()["keys"] == []
    assert client.delete(f"{KEYS}/{made['id']}", headers=people.owner).status_code == 404


def test_each_kind_of_key_works_only_where_it_belongs(client, people):
    ai_app = connect(client, people.owner, changes=True)
    api_key = client.post("/api/v1/account/tokens", headers=people.owner, json={"name": "ci"}).json()

    as_api_key = {"Authorization": f"Bearer {ai_app['secret']}"}
    assert client.get("/api/v1/auth/me", headers=as_api_key).status_code == 401
    graph = client.post("/graphql", headers=as_api_key, json={"query": "{ dashboard { __typename } }"})
    assert graph.json()["data"] is None and "Authentication required" in graph.text
    assert ask(client, api_key["token"]).status_code == 401

    listed = client.get("/api/v1/account/tokens", headers=people.owner).json()
    assert [key["name"] for key in listed] == ["ci"]
    assert client.delete(f"/api/v1/account/tokens/{ai_app['id']}", headers=people.owner).status_code == 404
    assert client.delete(f"{KEYS}/{api_key['id']}", headers=people.owner).status_code == 404


# ── The address ────────────────────────────────────────────────────────────


def test_an_ai_app_connects_and_looks(client, people):
    secret = connect(client, people.owner)["secret"]
    hello = ask(client, secret, "initialize", {"protocolVersion": "2025-06-18"})
    assert hello.json()["result"]["protocolVersion"] == "2025-06-18"
    assert hello.headers["content-type"].startswith("application/json")
    ready = client.post(
        "/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={"Authorization": f"Bearer {secret}"},
    )
    assert (ready.status_code, ready.content) == (202, b"")
    worked, said = call(client, secret, "list_teams")
    assert worked and "acme" in said and "other" not in said
    assert client.get(KEYS, headers=people.owner).json()["keys"][0]["lastUsedAt"]


def test_every_refused_key_gets_the_same_answer(client, people):
    revoked, expired = connect(client, people.owner, "a"), connect(client, people.owner, "b")
    client.delete(f"{KEYS}/{revoked['id']}", headers=people.owner)
    change(ApiToken, ApiToken.id == expired["id"], expires_at=datetime.now(UTC) - timedelta(seconds=1))
    answers = [ask(client, s) for s in ("tetra_wrong", "", revoked["secret"], expired["secret"])]
    answers.append(client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}))
    assert {a.status_code for a in answers} == {401}
    assert len({a.json()["detail"] for a in answers}) == 1
    assert all(a.headers["www-authenticate"] == "Bearer" for a in answers)


def test_a_person_who_left_or_changed_teams_takes_no_ai_app_along(client, people):
    secret = connect(client, people.member)["secret"]
    assert ask(client, secret).status_code == 200
    other = asyncio.run(team_id("other"))
    acme = asyncio.run(team_id("acme"))
    change(AdminUser, AdminUser.email == "member@acme.example", tenant_id=other)
    assert ask(client, secret).status_code == 401
    change(AdminUser, AdminUser.email == "member@acme.example", tenant_id=acme, is_active=False)
    assert ask(client, secret).status_code == 401


@pytest.mark.parametrize("everywhere", [True, False])
def test_the_switch_stops_every_key(client, people, everywhere):
    secret = connect(client, people.owner)["secret"]
    tenant = "" if everywhere else asyncio.run(team_id("acme"))

    async def off(session):
        session.add(PluginSwitch(plugin_key="mcp", tenant_id=tenant, enabled=False))

    in_database(off)
    answer = ask(client, secret)
    assert (answer.status_code, answer.json()["code"]) == (404, "plugin_disabled")
    assert client.get(KEYS, headers=people.owner).status_code == 404


def test_what_is_not_a_question_is_refused(client, people):
    secret = connect(client, people.owner)["secret"]
    headers = {"Authorization": f"Bearer {secret}"}
    assert client.get("/mcp", headers=headers).status_code == 405
    assert client.delete("/mcp", headers=headers).status_code == 405
    assert client.post("/mcp", headers=headers, content=b"{").status_code == 400
    assert client.post("/mcp", headers=headers, content=b"\xff\xfe").status_code == 400
    assert client.post("/mcp", headers=headers, json=[]).status_code == 400
    assert ask(client, secret, Origin="https://elsewhere.example").status_code == 403
    assert ask(client, secret, Origin="null").status_code == 403
    assert ask(client, secret, Origin="http://testserver").status_code == 200


def test_a_newer_client_is_told_in_a_way_that_makes_it_fall_back(client, people):
    """By the specification of 2026-07-28 a 400 without one of its own error codes does."""
    secret = connect(client, people.owner)["secret"]
    answer = ask(client, secret, "server/discover", **{"MCP-Protocol-Version": "2026-07-28"})
    assert answer.status_code == 400
    assert "error" not in answer.json()


def test_the_limit_per_minute_counts_questions_and_not_what_a_tool_asks(client, people, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_rate_limit_per_minute", 3)
    first, second = connect(client, people.owner, "a"), connect(client, people.owner, "b")
    assert [call(client, first["secret"], "list_teams")[0] for _ in range(3)] == [True] * 3
    refused = ask(client, first["secret"])
    assert refused.status_code == 429
    assert int(refused.headers["retry-after"]) > 0
    assert ask(client, second["secret"]).status_code == 200


# ── What it may do ─────────────────────────────────────────────────────────


def test_an_app_that_only_looks_may_ask_whether_a_repository_can_be_read(client, people, monkeypatch):
    """A question, although it is a POST. Making a key is a change."""
    async def readable(self, git_url, **more):
        return Read(True)

    monkeypatch.setattr("app.services.builder.Builder.readable", readable)
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    secret = connect(client, people.owner)["secret"]
    ok, said = call(client, secret, "check_repository", repository="github.com/acme/shop")
    assert ok and "The panel can read it." in said
    assert not call(client, secret, "make_deploy_key", repository="github.com/acme/shop", confirm=True)[0]


def test_an_app_that_only_looks_is_not_even_shown_the_rest(client, people):
    secret = connect(client, people.owner)["secret"]
    shown = {tool["name"] for tool in ask(client, secret).json()["result"]["tools"]}
    assert shown == {tool["name"] for tool in TOOLS if not tool["write"]}
    for tool in TOOLS:
        if tool["write"]:
            worked, said = call(client, secret, tool["name"], confirm=True)
            assert not worked and "only look" in said, tool["name"]


def restarts(monkeypatch) -> list[str]:
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    done = []

    async def restart_stack(self, project):
        done.append(project)
        return {"project": project}

    monkeypatch.setattr(DockerEngine, "restart_stack", restart_stack)
    return done


def app_of_acme(client, people) -> None:
    async def work(session):
        tenant = await session.scalar(select(Tenant.id).where(Tenant.slug == "acme"))
        session.add(TenantResource(
            tenant_id=tenant, provider="docker", resource_type="app", external_id="acme-web"
        ))

    in_database(work)


def test_a_change_needs_the_key_and_a_yes_and_is_written_down(client, people, monkeypatch):
    done = restarts(monkeypatch)
    app_of_acme(client, people)
    secret = connect(client, people.owner, "Claude Code", changes=True)["secret"]

    worked, said = call(client, secret, "restart_app", project="acme-web")
    assert not worked and "confirm=true" in said and done == []

    worked, said = call(client, secret, "restart_app", project="acme-web", confirm=True)
    assert worked, said
    assert done == ["acme-web"]
    assert client.post("/api/v1/apps/acme-web/restart", headers=people.owner).status_code == 200

    events = client.get("/api/v1/console/activity?action=app.restart", headers=people.owner).json()
    assert [(e["actor"], e["through"]) for e in events["events"]] == [
        ("owner@acme.example", ""), ("owner@acme.example", "Claude Code"),
    ]


@pytest.mark.parametrize("everywhere", [True, False])
def test_a_question_that_waited_is_refused_once_ai_apps_are_off(client, people, monkeypatch, everywhere):
    """A person's fifth question waits for a place. Whoever switches AI apps off meanwhile means it too."""
    done = restarts(monkeypatch)
    app_of_acme(client, people)
    secret = connect(client, people.owner, "Claude Code", changes=True)["secret"]
    tenant = "" if everywhere else asyncio.run(team_id("acme"))
    let_in = address._who

    async def let_in_just_before(request):
        found = await let_in(request)
        async with session_scope() as session:
            session.add(PluginSwitch(plugin_key="mcp", tenant_id=tenant, enabled=False))
        return found

    monkeypatch.setattr(address, "_who", let_in_just_before)
    worked, said = call(client, secret, "restart_app", project="acme-web", confirm=True)
    assert done == [] and not worked and "AI apps" in said


def test_making_and_disconnecting_are_written_down(client, people):
    made = connect(client, people.owner, "Claude")
    client.delete(f"{KEYS}/{made['id']}", headers=people.owner)
    events = client.get("/api/v1/console/activity?action=mcp.", headers=people.owner).json()["events"]
    assert [(e["action"], e["target"]) for e in events] == [
        ("mcp.disconnect", "Claude"), ("mcp.connect", "Claude"),
    ]
    assert made["secret"] not in str(events)


def test_an_ai_app_may_do_no_more_than_its_person(client, people):
    secret = connect(client, people.member, changes=True)["secret"]
    worked, said = call(
        client, secret, "create_database", name="shop-db", engine="postgres", confirm=True
    )
    assert not worked and "owners and admins" in said


def test_one_team_never_reaches_another(client, people, monkeypatch):
    done = restarts(monkeypatch)
    app_of_acme(client, people)
    secret = connect(client, people.other, changes=True)["secret"]
    assert "acme" not in call(client, secret, "list_deployments")[1]
    assert not call(client, secret, "get_team", team="acme")[0]
    assert not call(client, secret, "restart_app", project="acme-web", confirm=True)[0]
    assert done == []


def test_nobody_can_pretend_to_be_an_inner_call(client, people):
    made = connect(client, people.owner)
    for name in ("tetra.ai_app", "tetra-ai-app", "x-tetra-ai-app"):
        assert client.get("/api/v1/auth/me", headers={name: made["id"]}).status_code == 401


def test_many_questions_at_once_are_all_answered(client, people, monkeypatch):
    """With the connections of a real server: nobody who holds one waits for a second one for ever."""
    secret = connect(client, people.owner)["secret"]
    monkeypatch.setattr(get_settings(), "database_pool_size", 10)
    databases.forget_engine()
    with ThreadPoolExecutor(60) as pool:
        answers = list(pool.map(lambda _: call(client, secret, "list_teams"), range(120)))
    assert {worked for worked, _ in answers} == {True}


def test_work_in_the_background_still_says_what_started_it(client, people):
    """A deployment is recorded when it ends, long after the question was answered."""
    from app.models.audit import through

    async def run():
        async def later():
            await asyncio.sleep(0.01)
            async with session_scope() as session:
                session.add(AuditEvent(actor_email="x@acme.example", action="deploy.succeeded", target="t"))

        mark = through.set("Claude")
        task = asyncio.create_task(later())
        through.reset(mark)
        await task
        async with session_scope() as session:
            session.add(AuditEvent(actor_email="x@acme.example", action="deploy.failed", target="t"))
        async with session_scope() as session:
            rows = await session.scalars(select(AuditEvent).where(AuditEvent.target == "t"))
            return {row.action: row.through for row in rows}

    assert asyncio.run(run()) == {"deploy.succeeded": "Claude", "deploy.failed": ""}


# ── The team's owner, and platform staff ───────────────────────────────────


def test_an_owner_sees_how_many_and_can_disconnect_them(client, people):
    first, second = connect(client, people.member, "a"), connect(client, people.member, "b")
    mine = connect(client, people.owner)

    def counts(headers):
        team = client.get("/api/v1/team", headers=headers).json()["members"]
        return {m["email"].split("@")[0]: m["ai_apps"] for m in team}

    assert counts(people.owner) == {"owner": 1, "admin": 0, "member": 2}
    assert counts(people.member) == {"owner": 0, "admin": 0, "member": 0}

    team = client.get("/api/v1/team", headers=people.owner).json()["members"]
    member = next(m["id"] for m in team if m["email"].startswith("member@"))
    path = f"/api/v1/team/members/{member}/ai-apps"
    assert client.delete(path, headers=people.admin).status_code == 403
    assert client.delete(path, headers=people.other).status_code == 404
    assert client.delete(path, headers=people.owner).json() == {"disconnected": 2}
    assert {ask(client, key["secret"]).status_code for key in (first, second)} == {401}
    assert ask(client, mine["secret"]).status_code == 200


def test_the_audit_log_names_the_ai_app(client, people):
    async def work(session):
        session.add(AuditEvent(actor_email="a@b.example", action="app.restart", target="x", through="Claude"))

    in_database(work)
    rows = client.get("/api/v1/audit?action=app.restart", headers=people.platform).json()["events"]
    assert [row["through"] for row in rows] == ["Claude"]
    sheet = client.get("/api/v1/audit/export.csv?action=app.restart", headers=people.platform).text
    assert sheet.splitlines()[0].endswith(",through")
    assert sheet.splitlines()[1].endswith(",Claude")


def test_the_projects_of_the_team_are_listed(client, people):
    async def work(session):
        tenant = await session.scalar(select(Tenant.id).where(Tenant.slug == "acme"))
        session.add(WorkspaceProject(tenant_id=tenant, name="Shop", slug="shop"))

    in_database(work)
    secret = connect(client, people.member)["secret"]
    worked, said = call(client, secret, "list_team_projects", team="acme")
    assert worked and '"shop"' in said


# ── What an AI never gets ──────────────────────────────────────────────────


def test_the_key_of_platform_staff_reaches_only_their_own_team(client, people, monkeypatch):
    done = restarts(monkeypatch)
    app_of_acme(client, people)
    secret = connect(client, people.platform, changes=True)["secret"]
    assert "acme" in str(client.get("/api/v1/teams", headers=people.platform).json())
    assert "acme" not in call(client, secret, "list_teams")[1]
    assert not call(client, secret, "get_team", team="acme")[0]
    assert not call(client, secret, "restart_app", project="acme-web", confirm=True)[0]
    assert done == []
    # The person themselves is what they were.
    assert client.get("/api/v1/auth/me", headers=people.platform).json()["role"] == "platform_admin"
    assert client.get("/api/v1/audit", headers=people.platform).status_code == 200


def test_a_repository_address_is_shown_without_its_password(client, people):
    async def work(session):
        tenant = await session.scalar(select(Tenant.id).where(Tenant.slug == "acme"))
        session.add(Deployment(
            tenant_id=tenant, project="acme-web", git_url="https://me:s3cret@git.example/acme/web"
        ))
        session.add(TenantResource(
            tenant_id=tenant, provider="docker", resource_type="app", external_id="acme-web"
        ))

    in_database(work)
    worked, said = call(client, connect(client, people.owner)["secret"], "list_deployments")
    assert worked and "https://git.example/acme/web" in said
    assert "s3cret" not in said


def test_explaining_a_failure_for_an_ai_app_asks_no_other_ai(monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "set")

    asked = []

    class Anthropic:
        def __init__(self, **kwargs):
            asked.append(kwargs)
            raise RuntimeError("no network in tests")

    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(Anthropic=Anthropic))

    async def run(ai_app):
        through.set(ai_app)
        for diagnose in (anthropic_diagnoser, anthropic_error_diagnoser):
            with contextlib.suppress(RuntimeError):
                assert await diagnose("log", "error", "boom") is None

    asyncio.run(run("Claude"))
    assert asked == []
    asyncio.run(run(""))
    assert len(asked) == 2


def test_a_removed_person_gets_no_ai_app_back(client, people):
    made = connect(client, people.member)
    team = client.get("/api/v1/team", headers=people.owner).json()["members"]
    member = next(m["id"] for m in team if m["email"].startswith("member@"))
    assert client.delete(f"/api/v1/team/members/{member}", headers=people.owner).status_code == 200
    change(AdminUser, AdminUser.id == member, is_active=True)
    assert ask(client, made["secret"]).status_code == 401


def test_a_host_that_is_more_than_a_host_is_refused(client, people):
    secret = connect(client, people.owner)["secret"]
    for host in ("testserver/api/v1/databases/x/connection?y=", "a@testserver", "testserver#"):
        assert ask(client, secret, host=host).status_code == 400, host
        with pytest.raises(HTTPException):
            _address_inside(host)
    assert _address_inside("panel.example.com:8443") == "https://panel.example.com:8443"
    assert _address_inside("[::1]:80") == "https://[::1]:80"


def test_one_person_leaves_room_for_the_others(client, people, monkeypatch):
    free = threading.Event()
    running = []

    def slow(self, message):
        running.append(message)
        free.wait(20)
        return {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": ""}], "isError": False}}

    def wait_for(count):
        until = time.monotonic() + 15
        while len(running) < count and time.monotonic() < until:
            time.sleep(0.05)
        assert len(running) == count

    busy, other = connect(client, people.owner)["secret"], connect(client, people.other)["secret"]
    monkeypatch.setattr("app.modules.mcp.address.MCPServer.handle_message", slow)
    with ThreadPoolExecutor(12) as pool:
        asked = [pool.submit(call, client, busy, "list_teams") for _ in range(10)]
        wait_for(4)
        time.sleep(1)
        assert len(running) == 4
        asked.append(pool.submit(call, client, other, "list_teams"))
        wait_for(5)
        free.set()
        assert all(a.result()[0] for a in asked)
