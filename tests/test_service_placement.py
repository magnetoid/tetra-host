"""ADR 0019: services are created *into* an environment, and stack names are global."""

import asyncio
import base64
from datetime import UTC, datetime

from sqlalchemy import select

from app.db import session_scope
from app.models import AuditEvent, Deployment, WorkspaceApp
from app.services.app_catalog import AppTemplate
from app.services.builder import BuildError
from app.services.deployment_history import forget_app
from app.services.docker_engine import DockerEngineError
from app.services.placement import ensure_stack_name_free, why_taken
from tests.installs import installs_are_quick  # noqa: F401
from tests.kept_fakes import volumes  # noqa: F401  (fixture)
from tests.test_databases import _headers, _seed, engine_fakes  # noqa: F401  (fixture)


def _production_env(client, headers, team: str, project: str) -> str:
    created = client.post(f"/api/v1/teams/{team}/projects", json={"name": project}, headers=headers)
    assert created.status_code == 201, created.text
    return _production_id(client, headers, team, project)


def _production_id(client, headers, team: str, project: str) -> str:
    envs = client.get(
        f"/api/v1/teams/{team}/projects/{project}/environments", headers=headers
    ).json()
    return next(e["id"] for e in envs if e["slug"] == "production")


def _services(client, headers, team: str, **params) -> dict[str, dict]:
    resp = client.get(f"/api/v1/teams/{team}/apps", headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    return {a["name"]: a for a in resp.json()}


def _fake_template(monkeypatch):
    compose_b64 = base64.b64encode(b"services:\n  web:\n    image: nginx\n").decode()

    async def get_template(self, slug):
        return AppTemplate(slug=slug, name="Ghost", compose_b64=compose_b64)

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)


def test_database_is_created_into_an_environment(client, engine_fakes):  # noqa: F811
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    env_id = _production_env(client, h, "acme", "demo")

    r = client.post(
        "/api/v1/databases",
        json={"name": "shop-db", "engine": "postgres", "environment_id": env_id},
        headers=h,
    )
    assert r.status_code == 201, r.text

    services = _services(client, h, "acme", project="demo", environment="production")
    db = services["shop-db"]
    assert (db["kind"], db["database_id"], db["environment"]["id"]) == ("database", r.json()["id"], env_id)
    assert db["external_id"].startswith("tdb-")


def test_database_without_environment_goes_to_the_databases_project(client, engine_fakes):  # noqa: F811
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    r = client.post("/api/v1/databases", json={"name": "cache", "engine": "redis"}, headers=h)
    assert r.status_code == 201, r.text

    row = _services(client, h, "acme")["cache"]
    assert (row["kind"], row["project"]["slug"], row["environment"]["slug"]) == (
        "database", "databases", "production",
    )

    # Deleting the database drops its service row.
    assert client.delete(f"/api/v1/databases/{r.json()['id']}", headers=h).status_code in (200, 204)
    assert "cache" not in _services(client, h, "acme")


def test_names_that_the_panel_clears_away_are_never_given(client, volumes):  # noqa: F811
    """It removes its own helpers and copies by how their names begin or what is in them."""
    async def go():
        team = await _seed("acme")
        answers = {}
        for name in ("tetra-fill-x", "tetra-size-x", "tetra-import-x", "tetra-backup-x", "a_next-b", "tetra-site", "next-b"):
            async with session_scope() as session:
                try:
                    await ensure_stack_name_free(session, team, name, verb="deployed")
                except DockerEngineError as exc:
                    answers[name] = (exc.code, exc.message)
        return answers

    refused = (422, "The panel uses names like this itself. Choose another name.")
    assert asyncio.run(go()) == dict.fromkeys(
        ("tetra-fill-x", "tetra-size-x", "tetra-import-x", "tetra-backup-x", "a_next-b"), refused
    )


def test_another_teams_environment_is_refused(client, engine_fakes, monkeypatch):  # noqa: F811
    asyncio.run(_seed("acme"))
    asyncio.run(_seed("beta"))
    foreign_env = _production_env(client, _headers(client, "beta"), "beta", "theirs")
    h = _headers(client, "acme")

    r = client.post(
        "/api/v1/databases",
        json={"name": "sneaky", "engine": "postgres", "environment_id": foreign_env},
        headers=h,
    )
    assert r.status_code == 404, r.text

    _fake_template(monkeypatch)
    r = client.post(
        "/api/v1/apps/install",
        json={"slug": "ghost", "name": "sneaky-app", "environment_id": foreign_env},
        headers=h,
    )
    assert r.status_code == 404, r.text
    assert engine_fakes["deployed"] == {}


def test_template_install_is_placed(client, engine_fakes, volumes, monkeypatch):  # noqa: F811
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    env_id = _production_env(client, h, "acme", "site")
    _fake_template(monkeypatch)

    r = client.post(
        "/api/v1/apps/install",
        json={"slug": "ghost", "name": "acme-blog", "environment_id": env_id},
        headers=h,
    )
    assert r.status_code == 200, r.text
    row = _services(client, h, "acme", project="site")["acme-blog"]
    assert (row["kind"], row["environment"]["id"], row["database_id"]) == ("app", env_id, None)


def _projects(client, headers, team: str) -> list[tuple[str, str]]:
    return [(p["slug"], p["name"]) for p in client.get(f"/api/v1/teams/{team}/projects", headers=headers).json()]


def _project_events() -> list[str]:
    async def go():
        async with session_scope() as session:
            return list(await session.scalars(
                select(AuditEvent.action).where(AuditEvent.action.in_(("project.create", "project.delete", "app.install")))
                .order_by(AuditEvent.created_at)
            ))
    return asyncio.run(go())


def test_a_template_is_installed_into_a_project_made_for_it(client, engine_fakes, volumes, monkeypatch):  # noqa: F811
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    _fake_template(monkeypatch)

    r = client.post(
        "/api/v1/apps/install", json={"slug": "ghost", "name": "acme-blog", "new_project": " My Blog "}, headers=h,
    )
    assert r.status_code == 200, r.text
    assert (r.json()["project"], r.json()["placed_in"]) == ("acme-blog", "my-blog")
    assert ("my-blog", "My Blog") in _projects(client, h, "acme")
    assert _services(client, h, "acme", project="my-blog")["acme-blog"]["environment"]["slug"] == "production"
    assert _project_events() == ["project.create", "app.install"]


def test_a_refused_installation_leaves_no_empty_project(client, engine_fakes, volumes, monkeypatch):  # noqa: F811
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    _fake_template(monkeypatch)
    install = {"slug": "ghost", "name": "acme-blog", "new_project": "My Blog"}

    # The name of the app can't be had.
    r = client.post("/api/v1/apps/install", json=install | {"name": "a_next-b"}, headers=h)
    assert r.status_code == 422, r.text
    assert (_projects(client, h, "acme"), _project_events()) == ([], [])

    # The server couldn't start it: it stays there with what went wrong, and can be tried again.
    async def broken(self, project, compose, env=None, **_):
        raise DockerEngineError(message="No such image.", code=502)

    with monkeypatch.context() as m:
        m.setattr("app.services.docker_engine.DockerEngine.deploy_public_stack", broken)
        r = client.post("/api/v1/apps/install", json=install, headers=h)
    assert r.status_code == 502, r.text
    assert "acme-blog" in _services(client, h, "acme", project="my-blog")
    [failed] = client.get("/api/v1/deploys", headers=h).json()
    assert (failed["status"], failed["error"]) == ("error", "No such image.")
    there = {"environment_id": _production_id(client, h, "acme", "my-blog")}
    again = {"slug": "ghost", "name": "acme-blog"} | there
    assert client.post("/api/v1/apps/install", json=again, headers=h).status_code == 200
    assert [d["status"] for d in client.get("/api/v1/deploys", headers=h).json()] == ["ready"]


def test_a_new_project_for_a_template_needs_a_free_name_and_no_other_place(client, engine_fakes, volumes, monkeypatch):  # noqa: F811
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    env_id = _production_env(client, h, "acme", "site")
    _fake_template(monkeypatch)

    def install(**where):
        return client.post("/api/v1/apps/install", json={"slug": "ghost", "name": "acme-blog"} | where, headers=h)

    taken = install(new_project="Site")
    assert (taken.status_code, taken.json()["detail"]) == (409, "A project named 'site' already exists.")
    assert install(new_project="   ").status_code == 422
    assert install(new_project="Blog", environment_id=env_id).status_code == 422
    assert [slug for slug, _ in _projects(client, h, "acme")] == ["site"]
    assert engine_fakes["deployed"] == {}


def test_git_deploy_is_placed_before_the_build(client, engine_fakes, monkeypatch):  # noqa: F811
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    env_id = _production_env(client, h, "acme", "api")

    async def build(self, git_url, ref, *, project, on_line=None):
        raise BuildError(message="no network in tests")

    monkeypatch.setattr("app.services.builder.Builder.build_from_git", build)
    r = client.post(
        "/api/v1/deploys/git",
        json={"git_url": "https://github.com/x/y.git", "name": "acme-api", "environment_id": env_id},
        headers=h,
    )
    assert r.status_code == 200, r.text

    async def placed():
        async with session_scope() as session:
            row = await session.scalar(select(WorkspaceApp).where(WorkspaceApp.external_id == "acme-api"))
            return row.environment_id, row.kind

    assert asyncio.run(placed()) == (env_id, "app")
    # The failed build keeps its deployment row, so the service stays in its environment.
    assert "acme-api" in _services(client, h, "acme", project="api")

    async def deployment_rows():
        async with session_scope() as session:
            return len((await session.scalars(
                select(Deployment).where(Deployment.project == "acme-api")
            )).all())

    assert asyncio.run(deployment_rows()) == 1


def test_a_name_stays_with_the_team_whose_app_isnt_removed_yet(client, engine_fakes, monkeypatch):  # noqa: F811
    """Its first deployment failed and gave its place in the plan back, but it is still in its project."""
    asyncio.run(_seed("acme"))
    beta = asyncio.run(_seed("beta"))
    _fake_template(monkeypatch)
    place = _production_env(client, _headers(client, "beta"), "beta", "api")

    async def left_over():
        async with session_scope() as session:
            session.add(Deployment(
                tenant_id=beta, project="wanted", status="error", git_url="https://github.com/a/b",
            ))
            session.add(WorkspaceApp(
                tenant_id=beta, environment_id=place, name="wanted", driver="engine", external_id="wanted",
            ))

    asyncio.run(left_over())
    h = _headers(client, "acme")
    for path, body in (
        ("/api/v1/apps/install", {"slug": "ghost", "name": "wanted"}),
        ("/api/v1/deploys/git", {"git_url": "https://github.com/x/y.git", "name": "wanted"}),
    ):
        refused = client.post(path, json=body, headers=h)
        assert (refused.status_code, refused.json()["detail"]) == (409, "The name 'wanted' is taken. Choose another name.")


def test_of_two_teams_with_one_name_the_first_may_go_on(client, engine_fakes):  # noqa: F811
    """Both first deployments failed, from the time when that left the name free."""
    acme, beta, gamma = (asyncio.run(_seed(slug)) for slug in ("acme", "beta", "gamma"))

    async def reasons():
        async with session_scope() as session:
            for minutes, team in ((0, acme), (1, beta)):
                session.add(Deployment(
                    tenant_id=team, project="wanted", status="error", git_url="https://github.com/a/b",
                    created_at=datetime(2026, 12, 1, 12, minutes, tzinfo=UTC),
                ))
        async with session_scope() as session:
            before = [bool(await why_taken(session, team, "wanted")) for team in (acme, beta, gamma)]
            # Nobody has opened a page since, so its place in a project isn't known either.
            await forget_app(session, acme, "wanted")
            return before, [bool(await why_taken(session, team, "wanted")) for team in (acme, beta, gamma)]

    assert asyncio.run(reasons()) == ([False, True, True], [True, False, True])


def test_stack_names_are_unique_across_tenants(client, engine_fakes, monkeypatch):  # noqa: F811
    asyncio.run(_seed("acme"))
    asyncio.run(_seed("beta", app="shared"))
    _fake_template(monkeypatch)
    h = _headers(client, "acme")

    r = client.post("/api/v1/apps/install", json={"slug": "ghost", "name": "shared"}, headers=h)
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "The name 'shared' is taken. Choose another name."

    r = client.post(
        "/api/v1/deploys/git",
        json={"git_url": "https://github.com/x/y.git", "name": "shared"},
        headers=h,
    )
    assert r.status_code == 409, r.text
    assert engine_fakes["deployed"] == {}
