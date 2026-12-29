"""Who may see, start, plan and restore backups, and what is never said."""

import asyncio

import httpx
import pytest
from backup_helpers import DB_KEY, FILES_KEY, WEB, World
from sqlalchemy import delete, select
from test_backup_storage import backblaze

from app.config import get_settings
from app.db import session_scope
from app.models import AuditEvent, Environment, TenantResource, WorkspaceApp, WorkspaceProject
from app.models.backup import Backup
from app.modules.backups import api, nightly, service
from tests.plugin_people import seed_people, team_id

API = "/api/v1/backups"
ADMIN = "/api/v1/admin/backups"
STORAGE = {"bucket": "backups", "key_id": "id", "secret": "very-secret"}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "backup_dir", str(tmp_path / "store"))
    monkeypatch.setattr(get_settings(), "backup_work_dir", str(tmp_path / "work"))
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    made = World()
    WEB["State"] = {"Running": True}
    monkeypatch.setattr(api, "BackupRunner", lambda: made.runner)
    monkeypatch.setattr(api, "Backblaze", lambda client: backblaze())
    # The tests do the work themselves, when they want it done.
    monkeypatch.setattr(api, "start_work", lambda: None)
    monkeypatch.setattr(service, "start_work", lambda: None)
    monkeypatch.setattr(nightly, "recover", lambda: None)
    return made


@pytest.fixture
def people(client, world):
    return seed_people(client)


async def _environment(slug):
    tenant = await team_id(slug)
    async with session_scope() as session:
        project = WorkspaceProject(tenant_id=tenant, slug="shop", name="Shop")
        session.add(project)
        await session.flush()
        env = Environment(tenant_id=tenant, project_id=project.id, slug="production", name="Production")
        session.add(env)
        await session.flush()
        session.add(WorkspaceApp(
            tenant_id=tenant, environment_id=env.id, name="shop", driver="engine", external_id="shop"
        ))
        session.add(TenantResource(
            tenant_id=tenant, provider="docker", resource_type="app", external_id="shop", display_name="shop",
        ))
        return env.id


@pytest.fixture
def env(people):
    return {"environment_id": asyncio.run(_environment("acme"))}


def set_up(client, people, *, storage=True):
    key = client.post(f"{ADMIN}/recovery-key", headers=people.platform).json()["key"]
    answer = client.post(f"{ADMIN}/recovery-key/confirm", headers=people.platform, json={"key": key})
    assert answer.status_code == 200, answer.text
    if storage:
        assert client.put(f"{ADMIN}/storage", headers=people.platform, json=STORAGE).status_code == 200
    return key


def work(world):
    async def all_of_it():
        while await world.runner.work():
            pass

    asyncio.run(all_of_it())


def backed_up(client, people, env, world, **how):
    set_up(client, people, **how)
    answer = client.post(API, headers=people.owner, params=env, json={})
    assert answer.status_code == 202, answer.text
    work(world)
    return {b["item"]: b for b in client.get(f"{API}/history", headers=people.owner, params=env).json()}


def audit():
    async def read():
        async with session_scope() as session:
            return [
                (e.action, e.target, e.details)
                for e in await session.scalars(select(AuditEvent).order_by(AuditEvent.created_at))
                if e.action.startswith("backup")
            ]

    return asyncio.run(read())


def test_before_it_is_set_up_it_says_so(client, people, env):
    seen = client.get(API, headers=people.member, params=env).json()
    assert (seen["ready"], seen["has_storage"]) == (False, False)
    assert seen["plan"] == {"time": "03:00", "days_here": 3, "days_away": 30, "paused_apps": []}
    answer = client.post(API, headers=people.owner, params=env, json={})
    assert (answer.status_code, answer.json()["detail"]) == (409, service.NOT_SET_UP)


def test_a_project_shows_what_each_app_has_and_its_last_backup(client, people, env, world):
    backed_up(client, people, env, world)
    seen = client.get(API, headers=people.member, params=env).json()
    assert seen["ready"] and seen["has_storage"] and seen["problem"] == ""
    app, = seen["apps"]
    assert (app["app"], app["name"], app["paused"]) == ("shop", "shop", False)
    assert {i["key"] for i in app["items"]} == {FILES_KEY, DB_KEY}
    last = app["items"][0]["last"]
    assert (last["status"], last["here"], last["away"], last["away_status"]) == ("ok", True, True, "ok")
    assert last["created_at"].endswith(("Z", "+00:00"))


def test_when_docker_is_down_it_shows_what_was_backed_up(client, people, env, world, monkeypatch):
    backed_up(client, people, env, world)

    async def down(argv, stdin, environment):
        return 1, "", "no docker"

    monkeypatch.setattr(world.engine, "_run", down)
    seen = client.get(API, headers=people.owner, params=env).json()
    assert seen["problem"].startswith("The server didn't answer.")
    assert len(seen["apps"][0]["items"]) == 2


def test_the_history_of_one_app(client, people, env, world):
    backed_up(client, people, env, world)

    async def another():
        async with session_scope() as session:
            session.add(WorkspaceApp(
                tenant_id=await team_id("acme"), environment_id=env["environment_id"], name="blog",
                driver="engine", external_id="blog",
            ))

    asyncio.run(another())

    def history(**more):
        return client.get(f"{API}/history", headers=people.member, params={**env, **more})

    assert history(app="shop").json() == history().json() != []
    assert history(app="blog").json() == []


def test_members_and_read_only_keys_only_look(client, people, env, world):
    backup = backed_up(client, people, env, world)[FILES_KEY]
    plan = {"time": "04:00", "days_here": 2, "days_away": 14}
    token = client.post(
        "/api/v1/account/tokens", headers=people.owner, json={"name": "ci", "read_only": True}
    ).json()["token"]
    for headers in (people.member, {"Authorization": f"Bearer {token}"}):
        assert client.get(API, headers=headers, params=env).status_code == 200
        assert client.get(f"{API}/history", headers=headers, params=env).status_code == 200
        assert client.post(API, headers=headers, params=env, json={}).status_code == 403
        assert client.put(f"{API}/plan", headers=headers, params=env, json=plan).status_code == 403
        assert client.post(
            f"{API}/{backup['id']}/restore", headers=headers, json={"confirm": "shop"}
        ).status_code == 403


def test_another_teams_backups_dont_exist(client, people, env, world):
    backup = backed_up(client, people, env, world)[FILES_KEY]
    plan = {"time": "04:00", "days_here": 2, "days_away": 14}
    other = people.other
    assert client.get(API, headers=other, params=env).status_code == 404
    assert client.get(f"{API}/history", headers=other, params=env).status_code == 404
    assert client.post(API, headers=other, params=env, json={}).status_code == 404
    assert client.put(f"{API}/plan", headers=other, params=env, json=plan).status_code == 404
    assert client.post(
        f"{API}/{backup['id']}/restore", headers=other, json={"confirm": "shop"}
    ).status_code == 404


def test_the_schedule(client, people, env):
    plan = {"time": "04:30", "days_here": 7, "days_away": 90, "paused_apps": ["shop"]}
    assert client.put(f"{API}/plan", headers=people.admin, params=env, json=plan).json() == plan
    seen = client.get(API, headers=people.member, params=env).json()
    assert seen["plan"] == plan and seen["apps"][0]["paused"]
    for wrong in ({"time": "24:00"}, {"days_here": 8}, {"days_away": 6}, {"paused_apps": ["nope"]}):
        answer = client.put(f"{API}/plan", headers=people.admin, params=env, json={**plan, **wrong})
        assert answer.status_code == 422, wrong
    assert audit() == [("backup.plan", "Production", "04:30 UTC, 7 days here, 90 days away")]


def test_the_schedule_can_be_changed_after_an_app_in_it_is_gone(client, people, env):
    """The console sends back what it was given, and has no switch for an app that isn't there."""
    plan = {"time": "04:30", "days_here": 7, "days_away": 90, "paused_apps": ["shop"]}
    assert client.put(f"{API}/plan", headers=people.admin, params=env, json=plan).status_code == 200

    async def gone():
        async with session_scope() as session:
            await session.execute(delete(TenantResource).where(TenantResource.external_id == "shop"))

    asyncio.run(gone())
    changed = client.put(f"{API}/plan", headers=people.admin, params=env, json={**plan, "time": "05:00"})
    assert (changed.status_code, changed.json()["time"]) == (200, "05:00")


def test_a_restore_is_started_and_refusals_are_written_down(client, people, env, world, monkeypatch):
    backup = backed_up(client, people, env, world)[FILES_KEY]
    ran = []

    async def run(self, backup_id):
        ran.append(backup_id)

    monkeypatch.setattr(api.Restores, "run", run)
    url = f"{API}/{backup['id']}/restore"
    wrong = client.post(url, headers=people.owner, json={"confirm": "shp"})
    assert (wrong.status_code, wrong.json()["detail"]) == (422, "Type shop to restore it.")
    good = client.post(url, headers=people.owner, json={"confirm": "shop"})
    assert (good.status_code, good.json()["restore_status"]) == (202, "running")
    again = client.post(url, headers=people.owner, json={"confirm": "shop"})
    assert (again.status_code, again.json()["detail"]) == (409, "shop is being restored already.")
    assert ran == [backup["id"]]
    assert [(a, t) for a, t, _ in audit() if "restore" in a] == [
        ("backup.restore_refused", backup["id"]), ("backup.restore", "shop"),
        ("backup.restore_refused", backup["id"]),
    ]


def test_a_backup_that_is_nowhere_cant_be_restored(client, people, env, world):
    backup = backed_up(client, people, env, world, storage=False)[FILES_KEY]
    assert (backup["here"], backup["away"], backup["away_status"]) == (True, False, "")

    async def lose():
        async with session_scope() as session:
            (await session.get(Backup, backup["id"])).here_id = ""

    asyncio.run(lose())
    answer = client.post(
        f"{API}/{backup['id']}/restore", headers=people.owner, json={"confirm": "shop"}
    )
    assert (answer.status_code, answer.json()["detail"]) == (
        409, "There is nothing in this backup to restore.",
    )


def test_only_platform_admins_see_the_platforms_side(client, people):
    calls = [
        ("GET", "", None), ("POST", "/recovery-key", None), ("POST", "/recovery-key/confirm", {"key": "x"}),
        ("PUT", "/storage", STORAGE), ("POST", "/panel", None), ("DELETE", "/some-id", None),
    ]
    for method, path, body in calls:
        assert client.request(method, ADMIN + path, headers=people.owner, json=body).status_code == 403, path


def test_the_key_and_the_secret_are_said_once(client, people, env, world):
    key = client.post(f"{ADMIN}/recovery-key", headers=people.platform).json()["key"]
    wrong = client.post(f"{ADMIN}/recovery-key/confirm", headers=people.platform, json={"key": "nope"})
    assert wrong.status_code == 422
    seen = client.get(ADMIN, headers=people.platform)
    assert seen.json()["recovery_key_made"] and seen.json()["recovery_key_confirmed_at"] is None
    right = client.post(f"{ADMIN}/recovery-key/confirm", headers=people.platform, json={"key": key})
    connected = client.put(f"{ADMIN}/storage", headers=people.platform, json=STORAGE)
    assert connected.json()["protected"] and connected.json()["bucket"] == "backups"
    # Once somebody has confirmed it, there is no other.
    assert client.post(f"{ADMIN}/recovery-key", headers=people.platform).status_code == 409
    seen = client.get(ADMIN, headers=people.platform)
    for text in (wrong.text, right.text, connected.text, seen.text, str(audit())):
        assert key not in text and "very-secret" not in text


def test_all_teams_those_with_failures_first(client, people, env, world):
    backed_up(client, people, env, world)
    asyncio.run(_environment("other"))
    seen = client.get(ADMIN, headers=people.platform).json()
    team, = seen["teams"]
    assert (team["team"], team["failed"], team["late"]) == ("Acme", 0, 0) and team["last_at"]
    assert team["here_bytes"] == team["away_bytes"] == 20

    async def fail():
        other = await team_id("other")
        async with session_scope() as session:
            session.add(Backup(
                tenant_id=other, environment_id="e", stack="blog", item=FILES_KEY, label="Files",
                kind="files", trigger="schedule", status="error", error="secret-file.txt",
            ))

    asyncio.run(fail())
    seen = client.get(ADMIN, headers=people.platform)
    assert [(t["team"], t["failed"]) for t in seen.json()["teams"]] == [("Other", 1), ("Acme", 0)]
    assert "secret-file" not in seen.text


def test_the_panels_own_backup(client, people, world, monkeypatch):
    set_up(client, people)
    started = client.post(f"{ADMIN}/panel", headers=people.platform)
    assert (started.status_code, started.json()["status"]) == (202, "waiting")
    assert len(client.get(ADMIN, headers=people.platform).json()["panel"]) == 1


def test_erasing_a_backup_drops_it_in_both_places(client, people, env, world):
    backup = backed_up(client, people, env, world)[FILES_KEY]
    world.said.clear()
    answer = client.delete(f"{ADMIN}/{backup['id']}", headers=people.platform)
    assert answer.status_code == 202 and "30 more days" in answer.json()["message"]
    # It goes on beside the request, on the app's own loop.
    for _ in range(100):
        left = client.get(f"{API}/history", headers=people.owner, params=env).json()
        if any(s.startswith("forget away") for s in world.said):
            break
    assert [b["item"] for b in left] == [DB_KEY]
    assert [s.split()[1] for s in world.said if s.startswith("forget")] == ["here", "away"]
    assert client.delete(f"{ADMIN}/nope", headers=people.platform).status_code == 404


def test_nothing_starts_where_the_panel_may_not_change_anything(client, people, env, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_provider_actions", False)
    assert client.post(API, headers=people.owner, params=env, json={}).status_code == 403


def test_a_refused_storage_key_is_said_in_words(client, people, monkeypatch):
    monkeypatch.setattr(api, "Backblaze", lambda client: backblaze(status=401))
    answer = client.put(f"{ADMIN}/storage", headers=people.platform, json=STORAGE)
    assert answer.status_code in {409, 422} and "very-secret" not in answer.text
    assert httpx.codes(answer.status_code) and answer.json()["detail"]
