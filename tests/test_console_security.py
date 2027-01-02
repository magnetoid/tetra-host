"""`/api/v1/console/projects/{slug}/security`: what to put right in a project."""

import asyncio

from sqlalchemy import update

from app.db import session_scope
from app.models import AdminUser, Deployment
from app.models.app_env import AppEnvVar
from app.modules.security.checks import _looks_secret
from app.services.docker_engine import DockerEngine, DockerEngineError, EdgeContainer
from app.services.secrets import encrypt
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401


def run(change):
    async def go():
        async with session_scope() as session:
            await change(session)

    asyncio.run(go())


def look(shop, **more) -> dict:  # noqa: F811
    answer = shop.call("GET", "/security", **more)
    assert answer.status_code == 200, answer.text
    checks = answer.json()["checks"]
    assert [c["state"] for c in checks] == sorted(
        (c["state"] for c in checks), key=["fix", "unknown", "ok"].index
    )
    return {c["id"]: c for c in checks}


def test_plain_passwords_are_named_but_never_shown(shop):  # noqa: F811
    team = asyncio.run(team_id("acme"))
    before = look(shop)["variables"]
    assert (before["state"], before["found"]) == ("ok", [])

    async def add(session):
        for key, value, secret in [
            ("SMTP_PASSWORD", "hunter2", False), ("STRIPE_API_KEY", "sk_1", True), ("COLOR", "red", False),
        ]:
            session.add(AppEnvVar(
                tenant_id=team, project=shop.made["app"], key=key, value=encrypt(value), is_secret=secret
            ))
        # The same name in another team is no business of this one.
        session.add(AppEnvVar(tenant_id="other", project=shop.made["app"], key="THEIR_TOKEN", value=encrypt("x")))

    run(add)
    answer = shop.call("GET", "/security")
    assert "hunter2" not in answer.text and "THEIR_TOKEN" not in answer.text
    check = look(shop)["variables"]
    assert check["state"] == "fix"
    assert [f["name"] for f in check["found"]] == ["SMTP_PASSWORD"]
    assert check["found"][0]["path"]== f"/projects/shop/apps/{shop.made['app']}/variables"


def test_what_counts_as_a_password():
    for key, value in [
        ("DB_PASSWORD", "x"), ("jwt_secret", "x"), ("GITHUB_TOKEN", "x"), ("APIKEY", "x"),
        ("DATABASE_URL", "postgres://app:pw@db:5432/app"), ("REDIS_URL", "redis://:pw@cache:6379"),
    ]:
        assert _looks_secret(key, value), key
    for key, value in [
        ("DB_PASSWORD", ""), ("DB_PASSWORD", "${{db.password}}"), ("NEXT_PUBLIC_API_KEY", "x"),
        ("DATABASE_URL", "postgres://db:5432/app"), ("PORT", "3000"), ("MONKEY", "x"),
    ]:
        assert not _looks_secret(key, value), key


def test_an_app_on_the_shared_network_is_found(shop, monkeypatch):  # noqa: F811
    def answers(proxy: str, stack: str):
        async def containers(self):
            return [EdgeContainer.read({"name": f"{stack}-app-1", "stack": stack, "state": "running", "proxy": proxy})]

        monkeypatch.setattr("app.services.docker_engine.DockerEngine.edge_containers", containers)

    answers("{{upstreams 3000}}", shop.made["app"])
    check = look(shop)["network"]
    assert (check["state"], len(check["found"])) == ("fix", 1)
    # Another team's app isn't told.
    answers("{{upstreams 3000}}", "theirs")
    assert look(shop)["network"]["state"] == "ok"
    answers(shop.made["app"] + "-app-1:3000", shop.made["app"])
    assert look(shop)["network"]["state"] == "ok"


def test_the_network_of_another_teams_app_isnt_told(shop, monkeypatch):  # noqa: F811
    """One of this team never went live, and what runs under its name is somebody else's."""
    async def containers(self):
        return [EdgeContainer.read({"name": "e", "stack": "errors", "state": "running", "proxy": "{{upstreams 80}}"})]

    async def failed(session):
        session.add(Deployment(tenant_id=await team_id("acme"), project="errors", status="error", git_url="https://github.com/a/b"))

    run(failed)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.edge_containers", containers)
    shop.call_api("GET", "/console/projects")  # Puts it into a project.
    checks = shop.call_api("GET", "/console/projects/errors/security").json()["checks"]
    assert next(c["state"] for c in checks if c["id"] == "network") == "ok"


def test_docker_silent_is_not_a_clean_bill(shop, monkeypatch):  # noqa: F811
    async def silent(self):
        raise DockerEngineError(message="no", code=503)

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.edge_containers", silent)
    assert look(shop)["network"]["state"] == "unknown"


def test_an_old_app_that_reaches_the_server_is_found(shop):  # noqa: F811
    team = asyncio.run(team_id("acme"))
    assert look(shop)["server-access"]["state"] == "ok"

    async def add(session):
        session.add(Deployment(tenant_id=team, project=shop.made["app"], status="ready", builder="app", image="portainer"))

    run(add)
    check = look(shop)["server-access"]
    assert check["state"] == "fix" and "control over Docker" in check["found"][0]["detail"]


def test_owners_without_a_second_step_are_named(shop):  # noqa: F811
    check = look(shop)["people"]
    assert check["state"] == "fix"
    assert [f["name"] for f in check["found"]] == ["admin@acme.example", "owner@acme.example"]
    # Only you can turn it on for yourself.
    assert [f["path"] for f in check["found"]] == ["", "/account/profile"]
    run(lambda s: s.execute(update(AdminUser).values(totp_enabled=True)))
    assert look(shop, who=shop.people.owner)["people"]["state"] == "ok"


def test_a_member_may_look_and_another_team_may_not(shop):  # noqa: F811
    assert look(shop, who=shop.people.member)
    assert shop.call("GET", "/security", who=shop.people.other).status_code == 404


def test_all_projects_at_once(client, shop, monkeypatch):  # noqa: F811
    team = asyncio.run(team_id("acme"))
    path = "/api/v1/console/security"
    asked = []
    real = DockerEngine.edge_containers

    async def counted(self):
        asked.append(1)
        return await real(self)

    monkeypatch.setattr(DockerEngine, "edge_containers", counted)

    async def add(session):
        session.add(AppEnvVar(
            tenant_id=team, project=shop.made["app"], key="SMTP_PASSWORD", value=encrypt("hunter2"), is_secret=False
        ))

    run(add)
    answer = client.get(path, headers=shop.people.owner)
    assert answer.status_code == 200 and "hunter2" not in answer.text
    (project,) = answer.json()["projects"]
    assert (project["slug"], project["name"]) == ("shop", "Shop")
    assert "variables" in {c["id"] for c in project["checks"]}
    assert all(c["state"] != "ok" for c in project["checks"])
    assert len(asked) <= 1
    assert client.get(path, headers=shop.people.other).json()["projects"] == []


def test_docker_that_is_silent_is_asked_once_for_all_projects(client, shop, monkeypatch):  # noqa: F811
    asked = []

    async def silent(self):
        asked.append(1)
        raise DockerEngineError(message="no answer", code=503)

    monkeypatch.setattr(DockerEngine, "edge_containers", silent)
    assert client.post("/api/v1/teams/acme/projects", headers=shop.people.owner, json={"name": "Second"}).is_success
    assert client.get("/api/v1/console/security", headers=shop.people.owner).status_code == 200
    assert len(asked) <= 1
