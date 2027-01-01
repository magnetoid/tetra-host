"""The panel knows whether an app that runs has the variables that are saved."""

import asyncio
import json

import pytest
import sqlalchemy as sa

from app.config import get_settings
from app.db import session_scope
from app.models import AppEnvVar, Deployment, ManagedDatabase, WorkspaceApp
from app.modules.databases.service import DatabasesService
from app.modules.deploys.app_settings import AppSettingsService
from app.modules.deploys.service import DeploysService
from app.modules.deploys.variables import AppVariables
from app.modules.deploys.variables_seen import Waiting, compare, seen, waiting, with_env
from app.modules.workspaces.service import WorkspaceService
from app.services import secrets
from app.services.docker_engine import DockerEngineError
from tests.deploy_fakes import FIRST, GIT, OLIVE, SECOND, deployment, first_deploy, host, settled  # noqa: F401
from tests.plugin_people import seed_people, team_id
from tests.test_deploy_volumes import disks, interrupted, keep, run  # noqa: F401

SAVED = Waiting(False, "", [])
WAIT = Waiting(True, FIRST, [])


async def save(team, project="blog", *, build=False, **values):
    async with session_scope() as session:
        for key, value in values.items():
            await AppVariables(session, team, project).set(key, value, is_build_time=build)


def login(password) -> str:
    return secrets.encrypt(json.dumps({"user": "main", "database": "main", "password": password}))


async def ask(team, project="blog") -> Waiting:
    async with session_scope() as session:
        return await waiting(session, team, project)


async def change(row_id, **values):
    async with session_scope() as session:
        row = await session.get(Deployment, row_id)
        for name, value in values.items():
            setattr(row, name, value)


# ── The hashes ─────────────────────────────────────────────────────────────


def test_only_names_and_values_count(client):
    now = seen({"A": "1", "B": "2"}, {"A": "1"})
    assert compare(seen({"B": "2", "A": "1", "PORT": "8080"}, {"A": "1"}), now) is False
    for env, build in (({"A": "1"}, {"A": "1"}), ({"A": "1", "B": "3"}, {"A": "1"}), ({"A": "1", "B": "2"}, {})):
        assert compare(seen(env, build), now) is True
    assert compare(seen({"A": "1\nB=2"}, {"A": "1"}), now) is True
    assert compare(None, now) is None


def test_with_other_variables_the_build_stays(client):
    first = seen({"A": "1"}, {"A": "1"})
    assert with_env(first, {"A": "2"}) == {**first, "app": seen({"A": "2"}, {})["app"]}
    # What a build got isn't on record for versions from before.
    assert compare(with_env(None, {"A": "1"}), first) is None
    assert compare(with_env(None, {"A": "2"}), first) is True


def test_nobody_can_read_a_value_in_them_or_compare_them_without_the_secret(client, monkeypatch):
    first = seen({"PASSWORD": "hunter2"}, {})
    assert set(first) == {"key", "app", "build"} and "hunter2" not in json.dumps(first)
    monkeypatch.setattr(get_settings(), "app_secret", "another")
    again = seen({"PASSWORD": "hunter2"}, {})
    assert again["app"] != first["app"] and compare(first, again) is None


# ── An app ─────────────────────────────────────────────────────────────────


def test_what_is_changed_waits_until_it_is_deployed(client, host):  # noqa: F811
    async def scenario(team):
        await save(team, COLOR="red")
        row = await first_deploy(team)
        assert await ask(team) == SAVED
        assert "red" not in json.dumps((await deployment(row)).variables_seen)

        await save(team, COLOR="blue")
        assert await ask(team) == WAIT
        await save(team, COLOR="red")
        assert await ask(team) == SAVED, "taken back"

        await save(team, SIZE="xl")
        assert await ask(team) == WAIT
        async with session_scope() as session:
            await AppVariables(session, team, "blog").delete("SIZE", by=OLIVE)
        assert await ask(team) == SAVED
        async with session_scope() as session:
            await AppVariables(session, team, "blog").delete("COLOR", by=OLIVE)
        assert await ask(team) == WAIT

        await DeploysService(None).deploy_again(team, "blog", commit=FIRST)
        await settled()
        assert await ask(team) == SAVED

    run(client, scenario)


def test_a_mark_for_the_build_alone_waits_too(client, host):  # noqa: F811
    async def scenario(team):
        await save(team, COLOR="red")
        await first_deploy(team)
        await save(team, COLOR="red", build=True)
        assert await ask(team) == WAIT
        await DeploysService(None).deploy_again(team, "blog", commit=FIRST)
        await settled()
        assert await ask(team) == SAVED

    run(client, scenario)


async def _main_db(team, *, secret):
    """A database beside the app "blog"."""
    async with session_scope() as session:
        await WorkspaceService(session).sync()
        app = await session.scalar(sa.select(WorkspaceApp).where(WorkspaceApp.external_id == "blog"))
        session.add_all([
            ManagedDatabase(
                tenant_id=team, name="main-db", engine="postgres", version="17", project="tdb-main",
                environment_id=app.environment_id, secret=secret,
            ),
            WorkspaceApp(
                tenant_id=team, environment_id=app.environment_id, name="main-db", external_id="tdb-main", kind="database",
                driver="engine",
            ),
        ])


def test_a_new_password_of_a_database_waits(client, host, monkeypatch):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await _main_db(team, secret=login("one"))
        await save(team, DB_PASSWORD="${{main-db.password}}")
        await DeploysService(None).deploy_again(team, "blog", commit=FIRST)
        await settled()
        assert await ask(team) == SAVED
        async with session_scope() as session:
            db = await session.scalar(sa.select(ManagedDatabase))
            db.secret = login("two")
        assert await ask(team) == WAIT
        async with session_scope() as session:
            await session.execute(sa.delete(ManagedDatabase))
        assert await ask(team) == Waiting(None, "", ["DB_PASSWORD"]), "it can't be filled in"

    run(client, scenario)


def test_entering_a_reference_again_says_when_that_doesnt_help(client, host):  # noqa: F811
    """After the panel's secret changed, the password that a database was made with can't be read."""
    async def scenario(team):
        await first_deploy(team)
        await _main_db(team, secret=login("one"))
        await save(team, DB_PASSWORD="${{main-db.password}}")
        async with session_scope() as session:
            (await session.scalar(sa.select(ManagedDatabase))).secret = "made with another secret"
        assert (await ask(team)).unreadable == ["DB_PASSWORD"]
        with pytest.raises(DockerEngineError) as refused:
            await save(team, DB_PASSWORD="${{main-db.password}}")
        assert (refused.value.code, refused.value.message) == (
            422, "The panel can't read the password of main-db any more. "
            "Enter the value itself instead of ${{main-db.password}}.",
        )
        async with session_scope() as session:
            db = await session.scalar(sa.select(ManagedDatabase.id))
            with pytest.raises(DockerEngineError, match="can't read the password of main-db"):
                await DatabasesService().link_for_tenant(session, team, db, project="blog")
        await save(team, DB_PASSWORD="hunter2")
        assert (await ask(team)).unreadable == []

    run(client, scenario)


def test_a_rollback_starts_with_todays_variables_and_keeps_its_build(client, host):  # noqa: F811
    async def scenario(team):
        await save(team, COLOR="red", build=True)
        first = await first_deploy(team)
        await save(team, COLOR="blue", build=True)
        host.next = SECOND
        await DeploysService(None).deploy_again(team, "blog")
        await settled()
        assert await ask(team) == SAVED

        await DeploysService(None).rollback_for_tenant(team, first)
        await settled()
        assert await ask(team) == WAIT, "that image was built with the old color"

        await save(team, COLOR="blue")
        await change(first, variables_seen=None)
        await DeploysService(None).rollback_for_tenant(team, first)
        await settled()
        assert await ask(team) == Waiting(None, FIRST, [])

    run(client, scenario)


def test_when_nobody_knows_nothing_is_claimed(client, host):  # noqa: F811
    async def scenario(team):
        assert await ask(team) == Waiting(None, "", []), "not there"
        await save(team, COLOR="red")
        host.unbuildable = {FIRST}
        await first_deploy(team)
        assert await ask(team) == Waiting(None, "", []), "never live"
        host.unbuildable = set()
        row = await DeploysService(None).deploy_again(team, "blog")
        await settled()
        await change(row, variables_seen=None)
        assert await ask(team) == Waiting(None, FIRST, []), "from before"

    run(client, scenario)


def test_changes_are_only_applied_to_code_that_is_known(client, host):  # noqa: F811
    async def scenario(team):
        row = await first_deploy(team)
        await save(team, COLOR="red")

        async def reads_from(address):
            async with session_scope() as session:
                await AppSettingsService(session).update(team, "blog", {"repository": address}, by=OLIVE)

        await reads_from("https://github.com/example/shop.git")
        assert await ask(team) == Waiting(True, "", [])
        await reads_from("git@github.com:Example/blog.git")
        assert await ask(team) == WAIT, "the same one, written in another way"
        await change(row, commit="")
        assert await ask(team) == Waiting(True, "", [])

    run(client, scenario)


def test_a_preview_has_the_variables_of_its_app(client, host):  # noqa: F811
    async def scenario(team):
        await save(team, COLOR="red")
        await first_deploy(team)
        await DeploysService(None).deploy_preview_for_tenant(team, git_url=GIT, branch="photos", project="blog", port=3000)
        await settled()
        assert await ask(team, "blog-git-photos") == SAVED
        await save(team, COLOR="blue")
        assert await ask(team, "blog-git-photos") == Waiting(True, "", [])
        await DeploysService(None).deploy_again(team, "blog-git-photos")
        await settled()
        assert await ask(team, "blog-git-photos") == SAVED
        assert await ask(team) == WAIT

    run(client, scenario)


@pytest.mark.parametrize("origin", ["app", "import"])
def test_an_app_that_isnt_from_git_says_nothing(client, host, origin):  # noqa: F811
    async def scenario(team):
        await change(await first_deploy(team), builder=origin)
        assert await ask(team) == Waiting(None, "", [])

    run(client, scenario)


def test_a_version_that_stays_up_though_it_failed_has_them(client, host, disks):  # noqa: F811
    async def scenario(team):
        await save(team, COLOR="red")
        await keep(team)
        host.dies = {FIRST}
        row = await first_deploy(team)
        assert (await deployment(row)).status == "error"
        assert await ask(team) == SAVED
        await save(team, COLOR="blue")
        assert await ask(team) == WAIT

    run(client, scenario)


def test_going_on_after_a_restart_starts_it_with_todays(client, host):  # noqa: F811
    async def scenario(team):
        await save(team, COLOR="red")
        await first_deploy(team)
        row = await interrupted(team)
        await change(row, variables_seen=seen({"COLOR": "red"}, {}))
        await save(team, COLOR="blue")
        DeploysService(None).work.go_on(row)
        await settled()
        assert (await deployment(row)).status == "ready"
        assert await ask(team) == SAVED

    run(client, scenario)


# ── A variable that can't be read ──────────────────────────────────────────


def test_an_unreadable_one_is_named_and_stops_a_deployment_before_the_build(client, host):  # noqa: F811
    async def scenario(team):
        await save(team, COLOR="red", SIZE="xl", EMPTY="")
        first = await first_deploy(team)
        async with session_scope() as session:
            await session.execute(
                sa.update(AppEnvVar).where(AppEnvVar.key.in_(["COLOR", "SIZE"])).values(value="made with another secret")
            )
        assert await ask(team) == Waiting(None, "", ["COLOR", "SIZE"])
        built = len(host.built)
        for start in (DeploysService(None).deploy_again(team, "blog"), DeploysService(None).rollback_for_tenant(team, first)):
            row = await start
            await settled()
            failed = await deployment(row)
            assert failed.error == "The panel can't read these variables any more: COLOR, SIZE. Enter them again, then deploy."
            assert failed.status == "error"
        assert len(host.built) == built and host.did.count(("up", "blog")) == 1
        await save(team, COLOR="red", SIZE="xl")
        assert await ask(team) == SAVED

    run(client, scenario)


def test_one_alone_is_named_alone(client):
    async def scenario(team):
        async with session_scope() as session:
            session.add(AppEnvVar(tenant_id=team, project="blog", key="COLOR", value="gone"))
            await session.flush()
            with pytest.raises(DockerEngineError) as problem:
                await AppVariables(session, team, "blog").filled_in()
        assert problem.value.message == "The panel can't read the variable COLOR any more. Enter it again, then deploy."

    run(client, scenario)


# ── Asked for by its stack name ────────────────────────────────────────────


def test_the_cli_and_ai_apps_ask_by_the_apps_name(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await save(team, COLOR="red")

    people = seed_people(client)

    async def go():
        await scenario(await team_id("acme"))

    asyncio.run(go())
    path = "/api/v1/deploys/blog/env/waiting"
    assert client.get(path, headers=people.member).json() == {"waiting": True, "applies": FIRST, "unreadable": []}
    nobody_knows = {"waiting": None, "applies": "", "unreadable": []}
    assert client.get(path, headers=people.other).json() == nobody_knows, "another team's app"


# ── The column ─────────────────────────────────────────────────────────────


def test_the_migration_goes_up_down_and_up_again(tmp_path):
    from alembic import command
    from tests.test_alembic import _alembic_config

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    config = _alembic_config()

    def go(step, revision):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            step(config, revision)

    def there():
        return "variables_seen" in {c["name"] for c in sa.inspect(engine).get_columns("deployments")}

    Deployment.__table__.create(engine)
    go(command.stamp, "0032_app_volumes")
    go(command.upgrade, "0033_variables_seen")
    go(command.downgrade, "0032_app_volumes")
    assert not there()
    with engine.begin() as connection:
        connection.execute(sa.text(
            "INSERT INTO deployments (id, tenant_id, project, git_url, ref, status, builder, image, 'commit', domain, port, log, error, created_at, updated_at) "
            "VALUES ('d1', 't', 'blog', '', 'main', 'ready', '', '', '', '', 0, '', '', '2026-12-01', '2026-12-01')"
        ))
    go(command.upgrade, "0033_variables_seen")
    assert there()
    with engine.connect() as connection:
        assert connection.scalar(sa.select(Deployment.variables_seen)) is None
