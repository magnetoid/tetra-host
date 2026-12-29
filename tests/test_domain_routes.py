"""Own addresses get a route of their own, so the app isn't started again for them."""

import asyncio
import json

import pytest
import yaml
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import Deployment, Domain, TenantResource
from app.models.deployment import BUILDER_IMPORT, BUILDER_TEMPLATE, STATUS_READY
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.domains.routes_stack import DomainRoutes, route_compose
from app.modules.domains.service import DomainsService
from app.modules.domains.upkeep import log_requests_of_own_domains
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.edge import LOG_LABELS, apply_edge
from tests.deploy_fakes import deployment, first_deploy, host  # noqa: F401
from tests.plugin_people import seed_people, team_id

ROUTES = "blog_domains"


@pytest.fixture
def edge(host, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "edge_network", "tetra-edge")

    async def proof(name):
        async with session_scope() as session:
            return list(await session.scalars(select(Domain.token)))

    monkeypatch.setattr("app.modules.domains.service._dig_txt_resolver", proof)
    return host


@pytest.fixture
def acme(client, edge):
    people = seed_people(client)
    asyncio.run(first_deploy(asyncio.run(team_id("acme"))))
    edge.did.clear()
    return people


def connect(client, people, hostname: str, project: str = "blog") -> str:
    added = client.post(
        "/api/v1/domains", headers=people.owner, json={"project": project, "hostname": hostname}
    )
    assert added.status_code == 200, added.text
    proven = client.post(f"/api/v1/domains/{added.json()['id']}/verify", headers=people.owner)
    assert proven.status_code == 200, proven.text
    return added.json()["id"]


def label(host, stack: str, key: str = "tetra") -> str:  # noqa: F811
    (service,) = yaml.safe_load(host.images[stack])["services"].values()
    return service["labels"][key]


# ── What the route is ─────────────────────────────────────────────────────


def test_route_names_the_container_and_port():
    (route,) = yaml.safe_load(
        route_compose(["www.acme.example", "acme.example"], "blog-app-1:3000")
    )["services"].values()
    assert route["labels"] == {
        "tetra": "http://acme.example, http://www.acme.example",
        "tetra.reverse_proxy": "blog-app-1:3000",
        **LOG_LABELS,
    }
    assert route["network_mode"] == "none"
    assert route["entrypoint"] == ["sleep", "infinity"]
    assert route["restart"] == "unless-stopped"
    assert route["image"] == get_settings().edge_route_image


def _engine(lines: list[dict]) -> DockerEngine:
    async def runner(argv, stdin, env):
        assert argv[1:3] == ["ps", "--all"] and "label=tetra" in argv
        return 0, "\n".join(json.dumps(line) for line in lines), ""

    return DockerEngine(runner=runner)


def _line(name: str, stack: str, sites: str, proxy: str, state: str = "running") -> dict:
    return {"name": name, "stack": stack, "sites": sites, "proxy": proxy, "state": state}


@pytest.mark.parametrize(
    ("proxy", "expected"),
    [
        ("{{upstreams 3000}}", ("blog-app-1", "3000")),
        ("{{upstreams}}", ("blog-app-1", "80")),
        ("{{upstreams http 8080}}", ("blog-app-1", "8080")),
    ],
)
def test_the_app_is_found_by_its_label(proxy, expected):
    engine = _engine([
        _line("other-app-1", "other", "http://other.apps.example", "{{upstreams 1}}"),
        _line("1a2b_blog-app-1", "blog", "http://blog.apps.example", "{{upstreams 9}}", "exited"),
        _line("blog-app-1", "blog", "http://blog.apps.example", proxy),
    ])
    assert asyncio.run(engine.public_container("blog")) == expected
    assert asyncio.run(engine.public_container("missing")) is None


# ── Connecting and disconnecting ──────────────────────────────────────────


def test_app_is_not_restarted(client, acme, edge):
    connect(client, acme, "www.acme.example")
    assert edge.did == [("up", ROUTES)]
    assert label(edge, ROUTES) == "http://www.acme.example"
    assert label(edge, ROUTES, "tetra.reverse_proxy") == "blog-app-1:3000"


def test_no_address_is_in_two_places(client, acme, edge):
    connect(client, acme, "www.acme.example")
    connect(client, acme, "acme.example")
    assert label(edge, ROUTES) == "http://acme.example, http://www.acme.example"
    assert label(edge, "blog") == "http://blog.apps.example"

    again = client.post("/api/v1/deploys/blog/redeploy", headers=acme.owner, json={})
    assert again.status_code == 200, again.text
    asyncio.run(asyncio.sleep(0))
    assert "acme.example" not in label(edge, "blog")


def test_an_address_that_another_container_still_names_is_left_out(client, acme, edge):
    """An app deployed before this version names its own addresses itself until its next one. The
    router refuses a configuration with an address in it twice, and then no app works."""
    edge.images["blog"] = edge.images["blog"].replace(
        "http://blog.apps.example", "http://blog.apps.example, http://www.acme.example"
    )
    connect(client, acme, "www.acme.example")
    assert ROUTES not in edge.images
    connect(client, acme, "acme.example")
    assert label(edge, ROUTES) == "http://acme.example"


def test_the_route_of_an_app_that_is_another_teams_by_now_is_left_alone(client, acme, edge):
    """The first deployment of a team failed and gave the name back. The address it had proven meanwhile stays."""
    async def left_over():
        async with session_scope() as session:
            other = Domain(
                tenant_id=await team_id("other"), project="blog", hostname="www.other.example", status="verified", token="t",
            )
            session.add(other)
            await session.flush()
            return other.id

    connect(client, acme, "www.acme.example")
    domain = asyncio.run(left_over())
    edge.did.clear()
    again = client.post(f"/api/v1/domains/{domain}/verify", headers=acme.other)
    assert again.status_code == 200, again.text
    assert client.delete(f"/api/v1/domains/{domain}", headers=acme.other).status_code == 200
    assert label(edge, ROUTES) == "http://www.acme.example"


def test_an_address_that_led_to_another_teams_app_no_longer_does_once_it_is_deleted(client, acme, edge):
    """From the time when a name was free after a failed first deployment, and its address found the next app."""
    async def left_over():
        async with session_scope() as session:
            other = Domain(
                tenant_id=await team_id("other"), project="blog", hostname="www.other.example", status="verified", token="t",
            )
            session.add(other)
            await session.flush()
            return other.id

    domain = asyncio.run(left_over())
    edge.images[ROUTES] = route_compose(["www.other.example"], "blog:3000")
    assert client.delete(f"/api/v1/domains/{domain}", headers=acme.other).status_code == 200
    assert ROUTES not in edge.images


def test_the_state_of_an_address_doesnt_tell_how_another_teams_app_is(client, acme, edge):
    async def left_over():
        async with session_scope() as session:
            session.add(Domain(
                tenant_id=await team_id("other"), project="blog", hostname="www.other.example", status="verified", token="t",
            ))

    async def here(kind, name):
        return ["192.0.2.7"]

    asyncio.run(left_over())
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("app.modules.domains.dns_lookup.look_up", here)
        [seen] = client.get("/api/v1/domains", headers=acme.other).json()
    assert seen["reason"] == "Deploy the app once more."


def test_last_address_removes_the_route(client, acme, edge):
    first = connect(client, acme, "www.acme.example")
    second = connect(client, acme, "acme.example")
    assert client.delete(f"/api/v1/domains/{first}", headers=acme.owner).status_code == 200
    assert label(edge, ROUTES) == "http://acme.example"
    assert client.delete(f"/api/v1/domains/{second}", headers=acme.owner).status_code == 200
    assert ROUTES not in edge.images
    assert ("up", "blog") not in edge.did


def test_an_address_stays_when_its_route_cannot_be_removed(client, acme, edge, monkeypatch):
    """Otherwise the next one to connect it would have it in two places."""
    domain = connect(client, acme, "www.acme.example")

    async def silent(self, project, *, volumes=False):
        raise DockerEngineError(message="docker not available", code=503)

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.remove_stack", silent)
    answer = client.delete(f"/api/v1/domains/{domain}", headers=acme.owner)
    assert answer.status_code == 503
    assert client.get("/api/v1/domains", headers=acme.owner).json()[0]["status"] == "verified"


def test_docker_silent_does_not_stop_the_proof(client, acme, edge, monkeypatch):
    async def silent(self, *args, **kwargs):
        raise DockerEngineError(message="docker not available", code=503)

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.edge_containers", silent)
    connect(client, acme, "www.acme.example")
    assert client.get("/api/v1/domains", headers=acme.owner).json()[0]["status"] == "verified"


def test_nothing_is_started_while_actions_are_off(client, acme, edge, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_provider_actions", False)
    connect(client, acme, "www.acme.example")
    assert edge.did == []


def test_two_at_once_keep_both(client, acme, edge):
    async def both():
        team = await team_id("acme")
        routes = DomainRoutes(DockerEngine())

        async def one(hostname: str) -> None:
            async with session_scope() as session:
                service = DomainsService(routes=routes)
                domain = await service.add_for_tenant(
                    session, team, project="blog", hostname=hostname
                )
                await session.commit()
                await service.verify_for_tenant(session, team, domain.id)

        await asyncio.gather(one("a.acme.example"), one("b.acme.example"))

    asyncio.run(both())
    assert label(edge, ROUTES) == "http://a.acme.example, http://b.acme.example"


# ── Where the app comes from ──────────────────────────────────────────────


async def _seed_app(name: str, builder: str) -> None:
    team = await team_id("acme")
    async with session_scope() as session:
        session.add(
            TenantResource(
                tenant_id=team, provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP,
                external_id=name, display_name=name,
            )
        )
        session.add(
            Deployment(tenant_id=team, project=name, status=STATUS_READY, builder=builder)
        )


def test_template_app_gets_a_route(client, acme, edge):
    asyncio.run(_seed_app("wiki", BUILDER_TEMPLATE))
    edge.images["wiki"] = apply_edge(
        yaml.safe_dump(
            {"services": {"web": {"image": "wiki"}, "db": {"image": "pg"}}}, sort_keys=False
        ),
        project="wiki", port="8080",
    )
    connect(client, acme, "wiki.acme.example", project="wiki")
    assert label(edge, "wiki_domains", "tetra.reverse_proxy") == "wiki-web-1:8080"


def test_imported_app_is_refused(client, acme):
    asyncio.run(_seed_app("legacy", BUILDER_IMPORT))
    answer = client.post(
        "/api/v1/domains", headers=acme.owner,
        json={"project": "legacy", "hostname": "www.acme.example"},
    )
    assert (answer.status_code, answer.json()["detail"]) == (
        409, "This app was imported. Its addresses are still set up on the server.",
    )


def test_removed_app_takes_its_domains_along(client, acme, edge):
    connect(client, acme, "www.acme.example")
    waiting = client.post(
        "/api/v1/domains", headers=acme.owner, json={"project": "blog", "hostname": "acme.example"}
    )
    assert waiting.status_code == 200
    assert client.delete("/api/v1/apps/blog", headers=acme.owner).status_code == 200
    assert edge.images == {}
    assert client.get("/api/v1/domains", headers=acme.owner).json() == []


def test_first_deployment_after_verifying_adds_the_route(client, acme, edge):
    """Docker didn't answer when the address was proven. The next deployment makes up for it."""
    connect(client, acme, "www.acme.example")
    del edge.images[ROUTES]
    edge.did.clear()

    async def again():
        from app.modules.deploys.service import DeploysService
        from tests.deploy_fakes import settled

        deployment_id = await DeploysService(None).deploy_again(await team_id("acme"), "blog")
        await settled()
        return await deployment(deployment_id)

    row = asyncio.run(again())
    assert row.status == STATUS_READY, row.log
    assert [d for d in edge.did if "_next-" not in d[1]] == [("up", "blog"), ("up", ROUTES)]
    assert label(edge, ROUTES) == "http://www.acme.example"


def test_a_deployment_succeeds_when_the_route_fails(client, acme, edge, monkeypatch):
    connect(client, acme, "www.acme.example")

    async def silent(self):
        raise DockerEngineError(message="docker is busy", code=502)

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.edge_containers", silent)

    async def again():
        from app.modules.deploys.service import DeploysService
        from tests.deploy_fakes import settled

        deployment_id = await DeploysService(None).deploy_again(await team_id("acme"), "blog")
        await settled()
        return await deployment(deployment_id)

    row = asyncio.run(again())
    assert row.status == STATUS_READY
    assert "! the app's own domains aren't connected yet: docker is busy" in row.log


def test_names_of_route_stacks_are_refused_for_apps(client, acme):
    answer = client.post(
        "/api/v1/deploys/git", headers=acme.owner,
        json={"git_url": "https://github.com/example/x", "ref": "main", "name": "shop_domains"},
    )
    assert answer.status_code == 422
    assert "_domains" in answer.json()["detail"]


def test_an_older_app_with_the_name_of_the_route_is_left_alone(client, acme, edge):
    """Before routes were apart, anybody could call an app that."""

    async def older():
        async with session_scope() as session:
            session.add(
                TenantResource(
                    tenant_id=await team_id("other"), provider=PROVIDER_DOCKER,
                    resource_type=RESOURCE_TYPE_APP, external_id=ROUTES, display_name=ROUTES,
                )
            )

    asyncio.run(older())
    theirs = edge.images[ROUTES] = yaml.safe_dump({"services": {"app": {"image": "theirs"}}})
    domains = [connect(client, acme, name) for name in ("www.acme.example", "acme.example")]

    async def again():
        from app.modules.deploys.service import DeploysService
        from tests.deploy_fakes import settled

        deployment_id = await DeploysService(None).deploy_again(await team_id("acme"), "blog")
        await settled()
        return await deployment(deployment_id)

    row = asyncio.run(again())
    assert row.status == STATUS_READY
    assert "! the app's own domains aren't connected yet: The name 'blog_domains' is taken" in row.log
    for domain in domains:
        assert client.delete(f"/api/v1/domains/{domain}", headers=acme.owner).status_code == 200
    assert edge.images[ROUTES] == theirs
    assert not [what for what in edge.did if what[1] == ROUTES]


# ── Adding and deleting, as people meet it ────────────────────────────────


@pytest.mark.parametrize(
    ("path", "body"),
    [("/domains", {"project": "blog"}), ("/console/projects/blog/domains", {"app": "blog"})],
)
def test_a_claim_is_kept_before_anybody_is_asked(client, acme, edge, monkeypatch, path, body):
    """DNS and Docker take seconds. Until the claim is committed, nobody else can write."""
    kept: list[bool] = []

    async def slow(kind, name):
        async with session_scope() as session:
            kept.append(await session.scalar(select(Domain.hostname)) is not None)
        return []

    monkeypatch.setattr("app.modules.domains.dns_lookup.look_up", slow)
    added = client.post(f"/api/v1{path}", headers=acme.owner, json={**body, "hostname": "www.acme.example"})
    assert added.status_code in (200, 201), added.text
    assert kept and all(kept)


def test_deleting_says_when_the_app_still_answers(client, acme, edge):
    """One that was deployed before routes were apart names the address itself."""
    plain = connect(client, acme, "www.acme.example")
    gone = client.delete(f"/api/v1/domains/{plain}", headers=acme.owner).json()
    assert (gone["ok"], gone["message"]) == (True, "www.acme.example is deleted.")

    old = connect(client, acme, "acme.example")
    edge.images["blog"] = edge.images["blog"].replace(
        "http://blog.apps.example", "http://blog.apps.example, http://acme.example"
    )
    gone = client.delete(f"/api/v1/domains/{old}", headers=acme.owner).json()
    assert gone["message"] == (
        "acme.example is deleted. The app still opens there until its next deployment."
    )


def test_routes_that_arent_logged_are_made_again_once(client, edge, acme):
    connect(client, acme, "www.acme.example")
    route = yaml.safe_load(edge.images[ROUTES])
    for name in LOG_LABELS:
        del route["services"]["route"]["labels"][name]
    edge.images[ROUTES] = yaml.safe_dump(route)
    app = edge.images["blog"]
    asyncio.run(log_requests_of_own_domains(DockerEngine()))
    assert label(edge, ROUTES, "tetra.log.format") == "filter"
    assert edge.images["blog"] == app
    edge.did.clear()
    asyncio.run(log_requests_of_own_domains(DockerEngine()))
    assert edge.did == []


def test_routes_wait_while_the_routers_log_has_no_end(client, edge, acme, monkeypatch):
    connect(client, acme, "www.acme.example")
    route = yaml.safe_load(edge.images[ROUTES])
    for name in LOG_LABELS:
        del route["services"]["route"]["labels"][name]
    edge.images[ROUTES] = yaml.safe_dump(route)
    edge.did.clear()

    async def endless(self):
        return True

    monkeypatch.setattr(DockerEngine, "router_log_never_ends", endless)
    asyncio.run(log_requests_of_own_domains(DockerEngine()))
    assert edge.did == []
