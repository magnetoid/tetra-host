"""Deployments without Docker or Git: what would be built and started is written down."""

import asyncio
from types import SimpleNamespace

import pytest
import yaml

from app.config import get_settings
from app.db import session_scope
from app.models import AdminUser, Deployment
from app.modules.deploys import running
from app.modules.deploys.service import DeploysService
from app.services.builder import BuildError, BuildResult, Source
from app.services.docker_engine import (
    ContainerState,
    DockerEngineError,
    EdgeContainer,
    SingleContainer,
)
from app.services.health import HealthCheck

GIT = "https://github.com/example/blog.git"
FIRST = "1" * 40
SECOND = "2" * 40
OLIVE = AdminUser(email="olive@acme.example", full_name="Olive Owner")


@pytest.fixture
def host(monkeypatch):
    """``host.next`` is the commit a branch points at. ``host.broken`` holds commits whose app
    stops at once, ``host.dies`` those that stop once they have taken over, ``host.unbuildable`` those that don't build. ``host.did`` is what Docker did.
    ``host.strangers`` are stacks that somebody started by hand, ``host.fall_over`` those that Docker
    makes but can't start, and ``host.stay`` those that can't be removed. ``host.labels`` are those of
    every image that is built, and ``host.emptied`` the stacks that went with their volumes."""
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    monkeypatch.setattr(get_settings(), "apps_base_domain", "apps.example")
    state = SimpleNamespace(
        next=FIRST, broken=set(), dies=set(), unbuildable=set(), did=[], built=[], gate=None, images={}, down=False,
        strangers=set(), fall_over=set(), stay=set(), labels={}, emptied=set(),
        asked=None, writes=[
            "app-1  | 2026-12-23T10:00:00.120000000Z started",
            "app-1  | 2026-12-23T10:00:01.000000000Z Error: no such table",
        ],
    )

    async def build(self, git_url, ref, *, project, commit="", options=None, on_line=None, on_source=None, panel_access=False, access=None, **_):
        sha = commit or state.next
        state.built.append(SimpleNamespace(
            url=git_url, ref=ref, project=project, commit=sha, options=options,
            panel_access=panel_access, access=access, token=self.app_token,
        ))
        if on_source is not None:
            await on_source(Source(sha, "Ada Lind", f"Change {sha[0]}"))
        if state.gate is not None:
            await state.gate.wait()
        if sha in state.unbuildable:
            raise BuildError(message="npm err! missing module", code=502)
        return BuildResult(image=f"tetra-{project}:{sha[:12]}", builder="dockerfile", commit=sha, port=3000)

    async def up(self, project, compose_yaml, env=None, **_):
        state.did.append(("up", project))
        state.images[project] = compose_yaml
        if project in state.fall_over:
            raise DockerEngineError(message="no such network", code=502)

    async def down(self, project, *, volumes=False):
        if project in state.stay:
            raise DockerEngineError(message="the server is busy", code=502)
        state.did.append(("down", project))
        state.images.pop(project, None)
        if volumes:
            state.emptied.add(project)

    async def look(self, project):
        broken = state.broken if "_next-" in project else state.broken | state.dies
        stopped = any(sha[:12] in state.images[project] for sha in broken)
        return ContainerState("exited" if stopped else "running", "10.0.0.5")

    async def answer(address, port, path, host_name):
        return None

    async def logs(self, project, *, tail=200, since="", timestamps=False):
        state.asked = (project, tail, since)
        if state.down:
            raise DockerEngineError(message="docker not available", code=503)
        if timestamps:
            return "".join(f"{line}\n" for line in state.writes[-tail:])
        return "app-1  | started\napp-1  | Error: no such table"

    async def stacks(self):
        if state.down:
            raise DockerEngineError(message="docker not available", code=503)
        return [{"Name": name, "Status": "running(1)"} for name in state.images]

    async def names_in_use(self):
        if state.down:
            raise DockerEngineError(message="docker not available", code=503)
        return {*state.images, *state.strangers}

    async def left_under(self, stack):
        if stack in state.strangers:
            return {"somebody/else:1"}, set()
        services = yaml.safe_load(state.images[stack])["services"] if stack in state.images else {}
        return {service["image"] for service in services.values()}, set()

    async def labels_of(self, image):
        return state.labels

    async def edge_containers(self):
        """What `docker ps` would say about the stacks that were started here."""
        return [
            EdgeContainer.read({
                "name": f"{project}-{name}-1", "stack": project, "state": "running",
                "sites": service["labels"]["tetra"], "proxy": service["labels"]["tetra.reverse_proxy"],
                "log": service["labels"].get("tetra.log.format", ""),
            })
            for project, compose in state.images.items()
            for name, service in yaml.safe_load(compose)["services"].items()
            if "tetra" in (service.get("labels") or {})
        ]

    async def ensure_network(self, name, *, labels=None):
        return None

    async def let_router_in(self, project):
        return True

    async def look_at(self, container):
        return SingleContainer("running", frozenset({get_settings().edge_network}))

    async def exists(self, image):
        return True

    async def no_volumes(self):
        return {}

    async def no_mounts(self, project):
        return []

    monkeypatch.setattr("app.services.builder.Builder.build_from_git", build)
    engine = "app.services.docker_engine.DockerEngine."
    for name, fake in {
        "deploy_stack": up, "remove_stack": down, "container_state": look, "logs": logs, "list_stacks": stacks,
        "edge_containers": edge_containers, "ensure_network": ensure_network, "look_at": look_at,
        "let_router_in": let_router_in, "_all_volumes": no_volumes, "stack_mounts": no_mounts,
        "names_in_use": names_in_use, "left_under": left_under, "labels_of": labels_of,
    }.items():
        monkeypatch.setattr(engine + name, fake)
    monkeypatch.setattr("app.services.health.HealthCheck.__init__.__kwdefaults__", {
        **HealthCheck.__init__.__kwdefaults__, "probe": answer,
    })
    monkeypatch.setattr("app.services.registry.ImageRegistry.image_exists", exists)
    return state


async def settled() -> None:
    """Wait until every deployment that was started has ended."""
    while tasks := list(running._background_tasks):
        await asyncio.gather(*tasks, return_exceptions=True)


async def deployment(deployment_id: str) -> Deployment:
    async with session_scope() as session:
        row = await session.get(Deployment, deployment_id)
        assert row is not None
        return row


async def first_deploy(tenant_id: str, name: str = "blog", **more) -> str:
    deployment_id = await DeploysService(None).start_deploy_for_tenant(
        tenant_id, git_url=GIT, ref="main", name=name, port=3000, **more
    )
    await settled()
    return deployment_id
