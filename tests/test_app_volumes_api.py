"""`/api/v1/apps/{project}/volumes`: who may see and change the folders that an app keeps."""

import asyncio

import pytest
from sqlalchemy import delete, select

from app.config import get_settings
from app.db import session_scope
from app.models import AuditEvent, PreviewEnv, Tenant
from app.services.app_turns import being_filled, being_restored, one_at_a_time
from app.services.app_volumes import AppVolumes
from app.services.docker_engine import DockerEngine, DockerEngineError
from tests.deploy_fakes import host  # noqa: F401
from tests.kept_fakes import volumes  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401

AT = "/apps/shop/volumes"
UPLOADS = {"name": "uploads", "path": "/app/uploads"}


@pytest.fixture
def server(shop, volumes, monkeypatch):  # noqa: F811
    """What is on the server: ``there`` with the stack of each volume, ``running`` with the folder
    of each that the app has."""
    volumes.running = {}

    async def mounts(self, project):
        return [
            {"service": "app", "type": "volume", "name": name, "destination": path, "read_only": False}
            for name, path in volumes.running.items()
        ]

    monkeypatch.setattr(DockerEngine, "stack_mounts", mounts)
    return volumes


def used(project="shop", name="uploads"):
    async def go():
        async with session_scope() as session:
            await AppVolumes(session).mark_used(await team_id("acme"), project, [name])

    asyncio.run(go())


def test_a_manager_adds_moves_detaches_attaches_and_deletes(shop, server):  # noqa: F811
    added = shop.call_api("POST", AT, UPLOADS | {"path": "/app//uploads/"})
    assert (added.status_code, added.json()) == (201, UPLOADS | {"attached": True})
    assert shop.call_api("GET", AT).json()["volumes"] == [
        UPLOADS | {"attached": True, "in_use": False, "holds_files": False}
    ]
    server.there["shop_uploads"], server.running["shop_uploads"] = "shop", "/app/uploads"
    used()
    assert shop.call_api("GET", AT).json() == {
        "project": "shop", "can_change": True,
        "mounts": [{"service": "app", "type": "volume", "name": "shop_uploads", "destination": "/app/uploads", "read_only": False}],
        "volumes": [UPLOADS | {"attached": True, "in_use": True, "holds_files": True}],
    }
    assert shop.call_api("PATCH", f"{AT}/uploads", {"path": "/data"}).json()["path"] == "/data"
    assert shop.call_api("GET", AT).json()["volumes"][0]["in_use"] is False
    assert shop.call_api("PATCH", f"{AT}/uploads", {"attached": False}).json()["attached"] is False
    assert shop.call_api("PATCH", f"{AT}/uploads", {"attached": True}).json()["attached"] is True
    shop.call_api("PATCH", f"{AT}/uploads", {"attached": False})
    server.running.clear()
    gone = shop.call_api("DELETE", f"{AT}/uploads?confirm=uploads")
    assert (gone.status_code, gone.content, server.removed) == (204, b"", ["shop_uploads"])
    assert shop.call_api("GET", AT).json()["volumes"] == []

    async def written():
        async with session_scope() as session:
            events = await session.scalars(select(AuditEvent).where(AuditEvent.action.like("app.volume%")))
            return [(e.action, e.target, e.details) for e in events]

    assert sorted(asyncio.run(written())) == sorted([
        ("app.volume_add", "shop", "uploads at /app/uploads"), ("app.volume_move", "shop", "uploads to /data"),
        ("app.volume_detach", "shop", "uploads"), ("app.volume_attach", "shop", "uploads"),
        ("app.volume_detach", "shop", "uploads"), ("app.volume_delete", "shop", "uploads"),
    ])


CHANGES = [
    ("POST", AT, UPLOADS), ("PATCH", f"{AT}/uploads", {"attached": False}),
    ("DELETE", f"{AT}/uploads?confirm=uploads", None),
]


def test_a_member_may_only_look(shop, server):  # noqa: F811
    shop.call_api("POST", AT, UPLOADS)
    seen = shop.call_api("GET", AT, who=shop.people.member)
    assert seen.status_code == 200 and seen.json()["can_change"] is False and seen.json()["volumes"]
    for method, path, body in CHANGES:
        assert shop.call_api(method, path, body, who=shop.people.member).status_code == 403


def test_another_teams_app_is_refused(shop, server):  # noqa: F811
    shop.call_api("POST", AT, UPLOADS)
    for method, path, body in [("GET", AT, None), *CHANGES]:
        assert shop.call_api(method, path, body, who=shop.people.other).status_code == 403
    assert shop.call_api("GET", AT).json()["volumes"][0]["attached"] is True


def _left_from_a_failed_first_deploy(name="shop", *, team="other"):
    """The other team had tried the same name first. Its rows stay, and the name was free again."""
    from app.models import Deployment

    async def make():
        async with session_scope() as session:
            other = await team_id(team)
            session.add(Deployment(
                tenant_id=other, project=name, builder="nixpacks", status="error",
                git_url="https://github.com/a/b",
            ))
            await AppVolumes(session).add(other, name, "uploads", "/app/uploads")
            await AppVolumes(session).detach(other, name, "uploads")

    asyncio.run(make())


@pytest.mark.parametrize("kept", [False, True])
def test_who_had_the_name_before_neither_sees_nor_deletes_what_is_there_now(shop, server, kept):  # noqa: F811
    from app.models import KeptData, TenantResource

    _left_from_a_failed_first_deploy()
    _detached(shop, server)

    async def only_its_data_is_left():
        async with session_scope() as session:
            await session.execute(delete(TenantResource).where(TenantResource.external_id == "shop"))
            session.add(KeptData(stack="shop", tenant_id=await team_id("acme"), volumes=["shop_uploads"]))

    if kept:
        asyncio.run(only_its_data_is_left())
    for method, path, body in [("GET", AT, None), *CHANGES]:
        assert shop.call_api(method, path, body, who=shop.people.other).status_code == 403
    assert server.removed == [] and server.there == {"shop_uploads": "shop"}


def test_the_platforms_own_failed_app_isnt_mixed_up_with_a_teams_of_that_name(shop, server):  # noqa: F811
    """Platform admins may open every team's apps, but the volume they delete here would be the team's."""
    async def platform():
        async with session_scope() as session:
            return await session.scalar(select(Tenant.slug).where(Tenant.is_platform_scope.is_(True)))

    _left_from_a_failed_first_deploy(team=asyncio.run(platform()))
    _detached(shop, server)
    refused = shop.call_api("DELETE", f"{AT}/uploads?confirm=uploads", who=shop.people.platform)
    assert refused.status_code == 409
    assert server.removed == [] and server.there == {"shop_uploads": "shop"}


def test_an_app_that_never_ran_says_nothing_of_what_docker_has_under_its_name(shop, server):  # noqa: F811
    """Something on the server that the panel has no record of, such as a part of the panel itself."""
    _left_from_a_failed_first_deploy("errors")
    server.running = {"errors_postgres": "/var/lib/postgresql/data"}
    seen = shop.call_api("GET", "/apps/errors/volumes", who=shop.people.other).json()
    assert "errors_postgres" not in str(seen) and seen["volumes"]


def test_a_team_still_changes_an_app_whose_first_deploy_failed(shop, server):  # noqa: F811
    _left_from_a_failed_first_deploy("wiki")
    seen = shop.call_api("GET", "/apps/wiki/volumes", who=shop.people.other)
    assert seen.status_code == 200 and seen.json()["can_change"] is True


def test_nobody_waits_for_docker_to_write_to_the_database(shop, server, monkeypatch):  # noqa: F811
    """SQLite has one turn for everybody who writes, and a deployment would fail for it."""
    from app.services.quota import QuotaService

    did = []
    turn, owners, remove = QuotaService.wait_turn, DockerEngine.owners_of, DockerEngine.remove_volumes

    def noting(name, work):
        async def noted(*args, **more):
            did.append(name)
            return await work(*args, **more)
        return noted

    monkeypatch.setattr(QuotaService, "wait_turn", noting("turn", turn))
    monkeypatch.setattr(DockerEngine, "owners_of", noting("docker", owners))
    monkeypatch.setattr(DockerEngine, "remove_volumes", noting("docker", remove))
    _detached(shop, server)
    assert did[:2] == ["docker", "turn"]
    did.clear()
    assert _delete(shop) == (204, "")
    assert did == ["docker", "docker", "turn"]


@pytest.mark.parametrize("builder", ["app", "import", None])
def test_installed_imported_and_preview_apps_are_refused(shop, server, builder):  # noqa: F811
    from app.models import Deployment

    async def make():
        async with session_scope() as session:
            team = await team_id("acme")
            session.add(Deployment(
                tenant_id=team, project="wiki", builder=builder or "nixpacks", status="ready",
                git_url="https://github.com/a/b",
            ))
            if builder is None:
                session.add(PreviewEnv(
                    tenant_id=team, project="shop", branch="x", preview_project="wiki", domain=""
                ))
                await AppVolumes(session).add(team, "shop", "uploads", "/app/uploads")

    asyncio.run(make())
    seen = shop.call_api("GET", "/apps/wiki/volumes").json()
    # A preview shows what it gets from its app.
    assert seen["can_change"] is False and len(seen["volumes"]) == (builder is None)
    for method, path, body in CHANGES:
        assert shop.call_api(method, path.replace("shop", "wiki"), body).status_code == 409


def test_a_preview_removed_by_hand_leaves_nothing_behind(shop, server):  # noqa: F811
    """Its volumes were empty at its start, and kept ones would hold its name back at the next push."""
    from app.models import Deployment, TenantResource

    async def make():
        async with session_scope() as session:
            team = await team_id("acme")
            session.add_all([
                Deployment(tenant_id=team, project="shop-pr", builder="nixpacks", status="ready", git_url="https://github.com/a/b"),
                PreviewEnv(tenant_id=team, project="shop", branch="x", preview_project="shop-pr", domain=""),
                TenantResource(tenant_id=team, provider="docker", resource_type="app", external_id="shop-pr", display_name="x"),
            ])

    asyncio.run(make())
    server.there["shop-pr_uploads"] = "shop-pr"
    assert shop.call_api("DELETE", "/apps/shop-pr").status_code == 200
    assert server.down == [("shop-pr", True)] and server.there == {}


def _detached(shop, server):  # noqa: F811
    shop.call_api("POST", AT, UPLOADS)
    server.there["shop_uploads"] = "shop"
    used()
    shop.call_api("PATCH", f"{AT}/uploads", {"attached": False})


def _delete(shop, confirm="uploads"):  # noqa: F811
    answer = shop.call_api("DELETE", f"{AT}/uploads?confirm={confirm}")
    return answer.status_code, answer.json()["detail"] if answer.content else ""


def test_deleting_needs_the_name(shop, server):  # noqa: F811
    _detached(shop, server)
    assert _delete(shop, "")[0] == _delete(shop, "upload")[0] == 422
    assert server.removed == []


def test_one_that_is_attached_or_still_in_use_cant_be_deleted(shop, server):  # noqa: F811
    _detached(shop, server)
    server.running["shop_uploads"] = "/app/uploads"
    assert _delete(shop) == (409, "The running version still uses it. Deploy first.")
    server.running.clear()
    shop.call_api("PATCH", f"{AT}/uploads", {"attached": True})
    assert _delete(shop) == (409, "Detach the volume first.")
    assert server.removed == [] and len(shop.call_api("GET", AT).json()["volumes"]) == 1


@pytest.mark.parametrize("busy", ["deployed", "filled", "restored"])
def test_it_isnt_deleted_while_the_app_is_deployed_or_restored(shop, server, busy):  # noqa: F811
    _detached(shop, server)

    async def go():
        from app.modules.deploys.volumes import VolumesOfApp

        async with session_scope() as session:
            work = VolumesOfApp(session, await team_id("acme"), "shop").delete("uploads", confirm="uploads")
            with pytest.raises(DockerEngineError) as problem:
                await asyncio.wait_for(work, 5)
            assert problem.value.code == 409

    async def meanwhile():
        if busy == "restored":
            async with being_restored("shop"):
                await go()
        elif busy == "filled":
            with being_filled("shop"):
                await go()
        else:
            async with one_at_a_time("shop"):
                await go()

    asyncio.run(meanwhile())
    assert server.removed == []


def test_another_teams_volume_of_the_same_name_isnt_deleted_or_shown(shop, server):  # noqa: F811
    server.there["shop_uploads"] = "other"
    answer = shop.call_api("POST", AT, UPLOADS)
    assert (answer.status_code, answer.json()["detail"]) == (
        409, "The server already has data under this name. Choose another name."
    )
    assert shop.call_api("GET", AT).json()["volumes"] == []
    server.there.clear()
    _detached(shop, server)
    server.there["shop_uploads"] = "other"
    assert shop.call_api("GET", AT).json()["volumes"][0]["holds_files"] is False
    assert _delete(shop) == (204, "") and server.there == {"shop_uploads": "other"}


def test_looking_starts_no_container(shop, server, monkeypatch):  # noqa: F811
    shop.call_api("POST", AT, UPLOADS)

    async def refuse(self, *args, **more):
        raise AssertionError("a container was started")

    monkeypatch.setattr(DockerEngine, "run_once", refuse)
    assert shop.call_api("GET", AT).status_code == 200


def test_what_docker_doesnt_say_is_unknown(shop, server, monkeypatch):  # noqa: F811
    shop.call_api("POST", AT, UPLOADS)

    async def busy(self, project):
        await asyncio.sleep(60)

    monkeypatch.setattr(DockerEngine, "stack_mounts", busy)
    monkeypatch.setattr("app.modules.deploys.volumes.LIST_STACKS_SECONDS", 0.05)
    seen = shop.call_api("GET", AT).json()
    assert seen["mounts"] == [] and seen["volumes"] == [
        UPLOADS | {"attached": True, "in_use": None, "holds_files": None}
    ]


def test_its_row_stays_when_docker_couldnt_delete_it(shop, server):  # noqa: F811
    _detached(shop, server)
    server.stuck.add("shop_uploads")
    assert _delete(shop) == (502, "The files couldn't be deleted. Try again.")
    assert len(shop.call_api("GET", AT).json()["volumes"]) == 1


def test_nothing_changes_while_provider_actions_are_off(shop, server, monkeypatch):  # noqa: F811
    _detached(shop, server)
    monkeypatch.setattr(get_settings(), "enable_provider_actions", False)
    for method, path, body in CHANGES:
        assert shop.call_api(method, path, body).status_code == 403
    assert server.removed == []


def test_a_change_that_says_nothing_or_a_bad_folder_is_refused(shop, server):  # noqa: F811
    shop.call_api("POST", AT, UPLOADS)
    assert shop.call_api("PATCH", f"{AT}/uploads", {}).status_code == 422
    assert shop.call_api("PATCH", f"{AT}/uploads", {"path": "/etc"}).status_code == 422
    assert shop.call_api("PATCH", f"{AT}/nothing", {"path": "/x"}).status_code == 404
    assert shop.call_api("POST", AT, UPLOADS).status_code == 409


def test_nobody_attaches_a_volume_while_its_files_are_deleted(shop, server, monkeypatch):  # noqa: F811
    """The app would be given an empty one, and whoever deleted it would be told that it failed."""
    from app.modules.deploys.volumes import VolumesOfApp

    _detached(shop, server)
    remove = DockerEngine.remove_volumes

    async def go():
        team = await team_id("acme")
        deleting, go_on = asyncio.Event(), asyncio.Event()

        async def slow(self, names):
            deleting.set()
            await go_on.wait()
            return await remove(self, names)

        monkeypatch.setattr(DockerEngine, "remove_volumes", slow)

        async def work(what):
            async with session_scope() as session:
                return await what(VolumesOfApp(session, team, "shop"))

        gone = asyncio.create_task(work(lambda app: app.delete("uploads", confirm="uploads")))
        await deleting.wait()
        back = asyncio.create_task(work(lambda app: app.change("uploads", path=None, attached=True)))
        await asyncio.wait({back}, timeout=0.3)
        go_on.set()
        return await asyncio.gather(gone, back, return_exceptions=True)

    gone, back = asyncio.run(go())
    assert gone is None and str(back) == "Volume not found."
    assert server.there == {} and shop.call_api("GET", AT).json()["volumes"] == []
