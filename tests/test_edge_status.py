"""Whether visitors can get in at all: the router and its network."""

import asyncio
import json

import pytest
import yaml

from app.config import get_settings
from app.db import session_scope
from app.models.deployment import STATUS_READY
from app.modules.deploys.service import DeploysService
from app.services.docker_engine import DockerEngine
from app.services.edge import LOG_LABELS, apply_edge
from app.services.edge_status import EdgeStatus, edge_status
from tests.deploy_fakes import deployment, first_deploy, host, settled  # noqa: F401
from tests.plugin_people import seed_people, team_id


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(get_settings(), "edge_network", "tetra-edge")
    monkeypatch.setattr(get_settings(), "apps_base_domain", "apps.example")


def ask(code: int, out: str = "", err: str = "") -> EdgeStatus:
    async def runner(argv, stdin, env):
        assert argv[1] == "inspect" and argv[-1] == "tetra-caddy"
        return code, out, err

    return asyncio.run(edge_status(DockerEngine(runner=runner)))


def seen(status: str, *networks: str) -> str:
    return json.dumps({"status": status, "networks": dict.fromkeys(networks, {})})


def test_running():
    assert ask(0, seen("running", "tetra-edge")) == EdgeStatus(True, "")


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ((0, seen("exited", "tetra-edge")), "The router (tetra-caddy) is stopped."),
        ((0, seen("restarting", "tetra-edge")), "The router (tetra-caddy) is stopped."),
        ((0, seen("running", "bridge")), "The router (tetra-caddy) isn't on the network tetra-edge."),
        ((1, "", "Error: No such object: tetra-caddy"), "The router (tetra-caddy) isn't on this server."),
    ],
)
def test_not_working(answer, reason):
    assert ask(*answer) == EdgeStatus(False, reason)


def test_docker_silent():
    assert ask(1, "", "Cannot connect to the Docker daemon") == EdgeStatus(None, "Docker didn't answer.")


def test_docker_hangs(monkeypatch):
    monkeypatch.setattr("app.services.edge_status._PATIENCE", 0.01)

    async def runner(argv, stdin, env):
        await asyncio.sleep(5)

    assert asyncio.run(edge_status(DockerEngine(runner=runner))).works is None


def test_no_router_configured(monkeypatch):
    monkeypatch.setattr(get_settings(), "edge_network", "")

    async def runner(argv, stdin, env):
        raise AssertionError("nothing to ask")

    assert asyncio.run(edge_status(DockerEngine(runner=runner))).works is None


def test_everybody_learns_that_it_is_down_and_platform_admins_why(client, monkeypatch):
    people = seed_people(client)

    async def down(engine):
        return EdgeStatus(False, "The router (tetra-caddy) is stopped.")

    monkeypatch.setattr("app.modules.domains.api.edge_status", down)
    address = "/api/v1/domains/routing"
    assert client.get(address, headers=people.member).json() == {"works": False, "reason": ""}
    assert client.get(address, headers=people.platform).json() == {
        "works": False, "reason": "The router (tetra-caddy) is stopped.",
    }


# ── Deployments ───────────────────────────────────────────────────────────


@pytest.fixture
def networks(host, monkeypatch):  # noqa: F811
    made: list[str] = []

    async def ensure(self, name, *, labels=None):
        made.append(name)
        host.did.append(("network", name))

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.ensure_network", ensure)
    return made


def _deploy(client, monkeypatch, status: EdgeStatus):
    seed_people(client)

    async def answer(engine):
        return status

    monkeypatch.setattr("app.modules.deploys.taking_over.edge_status", answer)

    async def go():
        return await deployment(await first_deploy(await team_id("acme")))

    return asyncio.run(go())


def test_deployment_creates_the_missing_network(client, host, networks, monkeypatch):  # noqa: F811
    row = _deploy(client, monkeypatch, EdgeStatus(True, ""))
    assert row.status == STATUS_READY
    assert networks == ["tetra-edge"]
    assert host.did.index(("network", "tetra-edge")) < host.did.index(("up", "blog"))
    assert "visitors can't" not in row.log


def test_deployment_log_says_the_router_is_stopped(client, host, networks, monkeypatch):  # noqa: F811
    row = _deploy(client, monkeypatch, EdgeStatus(False, "The router (tetra-caddy) is stopped."))
    assert row.status == STATUS_READY
    assert "! visitors can't reach apps: the router isn't running on this server" in row.log


def test_going_on_after_a_restart_does_the_same(client, host, networks, monkeypatch):  # noqa: F811
    row = _deploy(client, monkeypatch, EdgeStatus(False, ""))
    networks.clear()

    async def go():
        async with session_scope() as session:
            (await session.get(type(row), row.id)).status = "building"
        DeploysService().work.go_on(row.id)
        await settled()
        return await deployment(row.id)

    again = asyncio.run(go())
    assert again.status == STATUS_READY
    assert networks == ["tetra-edge"]
    assert again.log.count("! visitors can't reach apps") == 2


@pytest.mark.parametrize(("log", "written_down"), [
    ({"Type": "json-file", "Config": {}}, False),
    ({"Type": "json-file", "Config": {"max-size": "10m"}}, True),
    ({"Type": "local", "Config": {}}, True),
    ({"Type": "journald", "Config": None}, True),
])
def test_requests_are_written_down_only_when_the_routers_log_has_an_end(log, written_down):
    sent = []

    async def runner(argv, stdin, env):
        if argv[1] == "inspect":
            return 0, json.dumps({"status": "running", "networks": {}, "log": log}), ""
        sent.append(yaml.safe_load(stdin))
        return 0, "", ""

    compose = apply_edge("services: {web: {image: x, labels: [mine=1]}}", project="blog", port="80")
    asyncio.run(DockerEngine(runner=runner).deploy_stack("blog", compose))
    labels = sent[0]["services"]["web"]["labels"]
    assert labels["tetra"] == "http://blog.apps.example" and labels["mine"] == "1"
    assert set(LOG_LABELS) <= set(labels) if written_down else not set(LOG_LABELS) & set(labels)
