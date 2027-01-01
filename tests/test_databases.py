"""Managed databases: create on the tenant network, connect, link, back up, restore, isolate."""

import asyncio
import gzip
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AdminUser,
    AppEnvVar,
    Environment,
    Plan,
    Tenant,
    TenantResource,
    WorkspaceApp,
    WorkspaceProject,
)
from app.models.database import DatabaseBackup, ManagedDatabase
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.apps.unfinished import take_back_unfinished, unfinished_installs
from app.modules.auth.service import AuthService
from app.modules.databases.service import DatabasesService, run_scheduled_backups
from app.services import db_engines
from app.services.app_turns import is_being_installed
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.secrets import decrypt
from app.services.tenant_network import apply_tenant_network, tenant_network_name
from tests.other_writer import somebody_else_saves

# Before any fixture swaps it for a fake.
REAL_LIST_STACKS = DockerEngine.list_stacks

DUMP = b"-- dump\nCREATE TABLE posts (id int);\n--\n-- PostgreSQL database dump complete\n--\n\n"


# ── pure helpers ──────────────────────────────────────────────────


def test_names_are_validated():
    assert db_engines.validate_name(" Blog-DB ") == "blog-db"
    for bad in ["ab", "1blog", "blog_db", "blog--db", "-blog", "app", "x" * 40]:
        with pytest.raises(db_engines.InvalidDatabaseSpec):
            db_engines.validate_name(bad)


def test_engine_and_version_are_validated():
    spec, version = db_engines.resolve_engine("Postgres", None)
    assert (spec.key, version) == ("postgres", "17")
    with pytest.raises(db_engines.InvalidDatabaseSpec):
        db_engines.resolve_engine("oracle", None)
    with pytest.raises(db_engines.InvalidDatabaseSpec):
        db_engines.resolve_engine("postgres", "9.6")


def test_compose_publishes_no_port_and_joins_the_tenant_network():
    spec, version = db_engines.resolve_engine("postgres", "16")
    creds = db_engines.new_credentials(spec, "blog-db")
    doc = yaml.safe_load(
        db_engines.compose_for_database(
            spec, version, name="blog-db", creds=creds, network="tetra-t-abc", mem_mb=256
        )
    )
    svc = doc["services"]["db"]
    assert svc["image"] == "postgres:16-alpine"
    assert "ports" not in svc
    assert svc["networks"] == {"tenant": {"aliases": ["blog-db"]}}
    assert doc["networks"]["tenant"] == {"name": "tetra-t-abc", "external": True}
    assert svc["volumes"] == ["data:/var/lib/postgresql/data"]
    assert svc["mem_limit"] == "256m"
    assert svc["environment"]["POSTGRES_DB"] == "blog_db"


def test_connection_url_escapes_the_password():
    spec = db_engines.ENGINES["mysql"]
    url = db_engines.connection_url(
        spec, host="shop", creds={"user": "shop", "password": "a/b@c", "database": "shop"}
    )
    assert url == "mysql://shop:a%2Fb%40c@shop:3306/shop"
    redis = db_engines.connection_url(db_engines.ENGINES["redis"], host="cache", creds={"password": "p"})
    assert redis == "redis://:p@cache:6379/0"


def test_a_postgres_restore_is_all_or_nothing(tmp_path):
    """Everything goes first, also what is newer than the backup, and only a whole dump is kept."""
    backup, target = tmp_path / "b.sql.gz", tmp_path / "restore.gz"
    backup.write_bytes(gzip.compress(DUMP))
    db_engines.write_restore(db_engines.ENGINES["postgres"], backup, target)
    before, after = gzip.decompress(target.read_bytes()).split(DUMP)
    assert before.startswith(b"BEGIN;\n") and b"DROP SCHEMA %I CASCADE" in before
    assert before.index(b"DROP SCHEMA") < before.index(b"CREATE SCHEMA public")
    assert b"COMMIT" not in before and after.strip() == b"COMMIT;"

    db_engines.write_restore(db_engines.ENGINES["mysql"], backup, target)
    assert gzip.decompress(target.read_bytes()) == DUMP


@pytest.mark.parametrize("cut", [
    gzip.compress(DUMP)[:-12], gzip.compress(DUMP[:30]), b"not packed at all",
], ids=["cut-off file", "cut-off dump", "not packed"])
def test_a_backup_that_isnt_whole_isnt_restored(tmp_path, cut):
    backup, target = tmp_path / "b.sql.gz", tmp_path / "restore.gz"
    backup.write_bytes(cut)
    with pytest.raises(db_engines.InvalidDatabaseSpec, match="isn't whole, so nothing was changed"):
        db_engines.write_restore(db_engines.ENGINES["postgres"], backup, target)
    assert not target.exists()


def test_apply_tenant_network_keeps_the_default_network():
    compose = yaml.safe_dump({"services": {"app": {"image": "x"}}})
    doc = yaml.safe_load(apply_tenant_network(compose, "tetra-t-abc"))
    assert doc["services"]["app"]["networks"] == ["default", "tetra-tenant"]
    assert doc["networks"]["tetra-tenant"] == {"name": "tetra-t-abc", "external": True}
    assert apply_tenant_network(compose, "") == compose


def test_tenant_network_name_is_short_and_stable():
    assert tenant_network_name("0b8e5c9a-1234-4bcd-9abc-def012345678") == "tetra-t-0b8e5c9a1234"
    assert tenant_network_name(None) == "tetra-t-platform"
    assert tenant_network_name(1) == "tetra-t-1"  # legacy integer tenant id


def test_ensure_network_creates_only_when_missing():
    calls: list[list[str]] = []

    async def runner(argv, stdin, env):
        calls.append(argv[1:])
        if argv[1:3] == ["network", "inspect"] and argv[3] == "missing":
            return 1, "", "Error: No such network"
        return 0, "", ""

    engine = DockerEngine(runner=runner)
    asyncio.run(engine.ensure_network("present"))
    asyncio.run(engine.ensure_network("missing", labels={"tetra.tenant": "t1"}))
    creates = [c for c in calls if c[:2] == ["network", "create"]]
    assert creates == [
        ["network", "create", "--driver", "bridge", "--label", "tetra.tenant=t1", "missing"]
    ]


# ── API ───────────────────────────────────────────────────────────


async def _seed(slug: str, *, app: str | None = None) -> str:
    async with session_scope() as session:
        plan = Plan(key=f"plan_{slug}", name="P", max_apps=5)
        session.add(plan)
        await session.flush()
        tenant = Tenant(name=slug, slug=slug, status="active", plan_id=plan.id)
        session.add(tenant)
        await session.flush()
        session.add(
            AdminUser(
                tenant_id=tenant.id, email=f"o@{slug}.test", full_name="Owner",
                password_hash=AuthService(session).hash_password("db-pass"), is_active=True,
            )
        )
        if app:
            session.add(
                TenantResource(
                    tenant_id=tenant.id, provider=PROVIDER_DOCKER,
                    resource_type=RESOURCE_TYPE_APP, external_id=app, display_name=app,
                )
            )
        return tenant.id


def _headers(client, slug: str) -> dict[str, str]:
    token = client.post(
        "/api/v1/auth/login", json={"email": f"o@{slug}.test", "password": "db-pass"}
    ).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def engine_fakes(monkeypatch, tmp_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "enable_provider_actions", True)
    monkeypatch.setattr(settings, "database_backup_dir", str(tmp_path / "backups"))
    state: dict = {"deployed": {}, "removed": [], "networks": [], "restored": [], "fail_dump": False}

    async def deploy_stack(self, project, compose, env=None, **_):
        state["deployed"][project] = compose
        return {"ok": True, "project": project}

    async def remove_stack(self, project, *, volumes=False):
        state["removed"].append((project, volumes))
        return {"ok": True}

    async def ensure_network(self, name, *, labels=None):
        state["networks"].append(name)

    async def list_stacks(self):
        return [{"Name": p, "Status": "running(1)"} for p in state["deployed"]]

    async def exec_to_gzip(self, project, service, script, path):
        if state["fail_dump"]:
            raise DockerEngineError(message="pg_dump: connection refused (exit 1)", code=502)
        with gzip.open(path, "wb") as fh:
            fh.write(DUMP)

    async def exec_from_gzip(self, project, service, script, path):
        with gzip.open(path, "rb") as fh:
            data = fh.read()
        async with session_scope() as session:
            finished = await session.scalars(select(DatabaseBackup).where(DatabaseBackup.status == "ok"))
            state["restored"].append((project, script, data, len(list(finished))))

    for name, fn in {
        "deploy_stack": deploy_stack, "remove_stack": remove_stack,
        "ensure_network": ensure_network, "list_stacks": list_stacks,
        "exec_to_gzip": exec_to_gzip, "exec_from_gzip": exec_from_gzip,
    }.items():
        monkeypatch.setattr(DockerEngine, name, fn)
    state["backup_dir"] = tmp_path / "backups"
    return state


def _wait(client, url, headers, done, timeout=5.0):
    deadline = time.monotonic() + timeout
    while True:
        body = client.get(url, headers=headers).json()
        if done(body):
            return body
        if time.monotonic() > deadline:
            raise AssertionError(f"not reached: {body}")
        time.sleep(0.02)


def test_create_connect_and_link(client, engine_fakes):
    tenant_id = asyncio.run(_seed("acme", app="blog"))
    h = _headers(client, "acme")

    r = client.post("/api/v1/databases", json={"name": "blog-db", "engine": "postgres"}, headers=h)
    assert r.status_code == 201, r.text
    db = r.json()
    assert (db["host"], db["port"], db["version"], db["backup_cron"]) == ("blog-db", 5432, "17", "0 3 * * *")
    assert engine_fakes["networks"] == [tenant_network_name(tenant_id)]
    (project, compose), = engine_fakes["deployed"].items()
    assert project.startswith("tdb-") and "blog-db" in compose

    listed = client.get("/api/v1/databases", headers=h).json()
    assert [(d["name"], d["status"]) for d in listed] == [("blog-db", "running(1)")]

    conn = client.get(f"/api/v1/databases/{db['id']}/connection", headers=h).json()
    assert conn["url"] == f"postgresql://blog_db:{conn['password']}@blog-db:5432/blog_db"

    dup = client.post("/api/v1/databases", json={"name": "blog-db", "engine": "mysql"}, headers=h)
    assert dup.status_code == 409

    # The database (created outside any environment) and the app don't share one yet.
    apart = client.post(
        f"/api/v1/databases/{db['id']}/link", json={"project": "blog"}, headers=h
    )
    assert apart.status_code == 409, apart.text
    assert "different environments" in apart.json()["detail"]

    services = {a["name"]: a for a in client.get("/api/v1/teams/acme/apps", headers=h).json()}
    moved = client.post(
        f"/api/v1/teams/acme/apps/{services['blog-db']['id']}/move",
        json={"environment_id": services["blog"]["environment"]["id"]},
        headers=h,
    )
    assert moved.status_code == 200, moved.text

    linked = client.post(
        f"/api/v1/databases/{db['id']}/link", json={"project": "blog"}, headers=h
    )
    assert linked.status_code == 200, linked.text

    async def env_value():
        async with session_scope() as session:
            row = await session.scalar(select(AppEnvVar).where(AppEnvVar.project == "blog"))
            return row.key, decrypt(row.value), row.is_secret

    # A reference, not a copy: the deploy fills in the current URL.
    assert asyncio.run(env_value()) == ("DATABASE_URL", "${{blog-db.url}}", False)

    foreign = client.post(
        f"/api/v1/databases/{db['id']}/link", json={"project": "not-mine"}, headers=h
    )
    assert foreign.status_code == 403


async def _environment(tenant_id: str) -> str:
    async with session_scope() as session:
        project = WorkspaceProject(tenant_id=tenant_id, slug="shop", name="Shop")
        session.add(project)
        await session.flush()
        env = Environment(tenant_id=tenant_id, project_id=project.id, slug="production", name="Production", kind="production")
        session.add(env)
        await session.flush()
        return env.id


async def _create(tenant_id: str, env: str) -> None:
    async with session_scope() as session:
        await DatabasesService().create_for_tenant(
            session, tenant_id, name="shop-db", engine="postgres", environment_id=env
        )


async def _left() -> tuple[int, int]:
    async with session_scope() as session:
        return (
            len(list(await session.scalars(select(ManagedDatabase)))),
            len(list(await session.scalars(select(WorkspaceApp)))),
        )


def test_others_can_save_while_a_database_starts(client, engine_fakes, monkeypatch):
    during: list = []

    async def go():
        tenant_id = await _seed("acme")
        service = DatabasesService()

        async def deploy_stack(self, project, compose, env=None, **_):
            await somebody_else_saves()
            async with session_scope() as session:
                [view] = await service.list_for_tenant(session, tenant_id)
                during.append(view.status)
                for refused in (
                    service.delete_for_tenant(session, tenant_id, view.db.id),
                    service.control_for_tenant(session, tenant_id, view.db.id, "stop"),
                    service.start_backup(tenant_id, view.db.id),
                ):
                    with pytest.raises(DockerEngineError) as error:
                        await refused
                    during.append((error.value.code, error.value.message))

        monkeypatch.setattr(DockerEngine, "deploy_stack", deploy_stack)
        await _create(tenant_id, await _environment(tenant_id))
        return await _left()

    assert asyncio.run(go()) == (1, 1)
    assert during == ["starting"] + [(409, "'shop-db' is still starting. Try again when it runs.")] * 3
    assert engine_fakes["removed"] == []


@pytest.mark.parametrize("how", ["fails", "is cancelled"])
def test_a_database_that_doesnt_start_leaves_nothing(client, engine_fakes, monkeypatch, how):
    async def go():
        tenant_id = await _seed("acme")
        env = await _environment(tenant_id)
        began = asyncio.Event()

        async def deploy_stack(self, project, compose, env=None, **_):
            began.set()
            if how == "fails":
                raise DockerEngineError("no such image", 502)
            await asyncio.Event().wait()

        monkeypatch.setattr(DockerEngine, "deploy_stack", deploy_stack)
        task = asyncio.create_task(_create(tenant_id, env))
        await asyncio.wait_for(began.wait(), 5)
        if how == "is cancelled":
            task.cancel()
        with pytest.raises((DockerEngineError, asyncio.CancelledError)):
            await task
        return await _left()

    assert asyncio.run(go()) == (0, 0)
    [(project, volumes)] = engine_fakes["removed"]
    assert project.startswith("tdb-") and volumes


def test_a_database_docker_cant_clear_stays_on_record(client, engine_fakes, monkeypatch):
    clear, tries = DockerEngine.remove_stack, []

    async def deploy_stack(self, project, compose, env=None, **_):
        raise DockerEngineError("no such image", 502)

    async def no_docker(self, project, *, volumes=False):
        tries.append(project)
        raise DockerEngineError("Docker is not available", 503)

    async def go():
        tenant_id = await _seed("acme")
        with pytest.raises(DockerEngineError, match="no such image"):
            await _create(tenant_id, await _environment(tenant_id))
        assert await _left() == (1, 1)
        while len(tries) < 3:
            await asyncio.sleep(0.01)
        monkeypatch.setattr(DockerEngine, "remove_stack", clear)
        async with asyncio.timeout(5):
            while is_being_installed(tries[0]):
                await asyncio.sleep(0.01)
        return await _left()

    monkeypatch.setattr(DockerEngine, "deploy_stack", deploy_stack)
    monkeypatch.setattr(DockerEngine, "remove_stack", no_docker)
    monkeypatch.setattr("app.services.undo.AGAIN_SECONDS", 0.01)
    assert asyncio.run(go()) == (0, 0)


def test_a_database_cut_off_by_a_restart_is_taken_back(client, engine_fakes, monkeypatch):
    async def deploy_stack(self, project, compose, env=None, **_):
        raise asyncio.CancelledError

    async def killed(*_):
        pass

    async def go():
        tenant_id = await _seed("acme")
        with pytest.raises(asyncio.CancelledError):
            await _create(tenant_id, await _environment(tenant_id))
        assert await _left() == (1, 1)
        await take_back_unfinished(client.app, await unfinished_installs())
        return await _left()

    ran = DockerEngine.deploy_stack
    monkeypatch.setattr(DockerEngine, "deploy_stack", deploy_stack)
    monkeypatch.setattr("app.modules.databases.service.undo", killed)
    assert asyncio.run(go()) == (0, 0)
    assert engine_fakes["removed"]

    async def one_that_runs():
        async with session_scope() as session:
            team = await session.scalar(select(Tenant.id).where(Tenant.slug == "acme"))
            env = await session.scalar(select(WorkspaceProject.id))
            env = await session.scalar(select(Environment.id).where(Environment.project_id == env))
        await _create(team, env)
        await take_back_unfinished(client.app, await unfinished_installs())
        return await _left()

    monkeypatch.setattr(DockerEngine, "deploy_stack", ran)
    assert asyncio.run(one_that_runs()) == (1, 1)


def test_a_restore_keeps_the_backup_it_restores(client, engine_fakes):
    """The backup that is made before it doesn't clear old ones away. This one is over the number to keep."""
    async def go():
        tenant_id = await _seed("acme")
        await _create(tenant_id, await _environment(tenant_id))
        root = Path(get_settings().database_backup_dir)
        async with session_scope() as session:
            db = await session.scalar(select(ManagedDatabase))
            db.backup_keep = 1
            ids = []
            for day in (1, 2, 3):
                backup = DatabaseBackup(
                    database_id=db.id, tenant_id=tenant_id, trigger="scheduled", status="ok",
                    filename=f"{day}.sql.gz", created_at=datetime(2026, 12, 30 - day, tzinfo=UTC),
                )
                session.add(backup)
                await session.flush()
                ids.append(backup.id)
                root.mkdir(parents=True, exist_ok=True)
                (root / backup.filename).write_bytes(gzip.compress(b"-- PostgreSQL database dump complete\n"))
            database_id = db.id
        await DatabasesService().start_restore(tenant_id, database_id, ids[2])
        while len(asyncio.all_tasks()) > 1:
            await asyncio.sleep(0.02)
        async with session_scope() as session:
            kept = await session.get(DatabaseBackup, ids[2])
            return kept and (kept.restore_status, kept.restore_error), (root / "3.sql.gz").exists()

    assert asyncio.run(go()) == (("ok", ""), True)


def test_databases_are_tenant_isolated(client, engine_fakes):
    asyncio.run(_seed("acme"))
    asyncio.run(_seed("rival"))
    acme, rival = _headers(client, "acme"), _headers(client, "rival")
    db = client.post("/api/v1/databases", json={"name": "shop", "engine": "mysql"}, headers=acme).json()

    assert client.get("/api/v1/databases", headers=rival).json() == []
    for method, path in [
        ("get", f"/api/v1/databases/{db['id']}"),
        ("get", f"/api/v1/databases/{db['id']}/connection"),
        ("get", f"/api/v1/databases/{db['id']}/backups"),
        ("post", f"/api/v1/databases/{db['id']}/backups"),
        ("post", f"/api/v1/databases/{db['id']}/stop"),
        ("delete", f"/api/v1/databases/{db['id']}"),
    ]:
        assert getattr(client, method)(path, headers=rival).status_code == 404, path
    # Same name in another tenant is fine: names are per tenant.
    other = client.post("/api/v1/databases", json={"name": "shop", "engine": "mysql"}, headers=rival)
    assert other.status_code == 201


def test_quota_and_disabled_actions(client, engine_fakes, monkeypatch):
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    monkeypatch.setattr(get_settings(), "max_databases_per_tenant", 1)
    assert client.post("/api/v1/databases", json={"name": "one", "engine": "redis"}, headers=h).status_code == 201
    over = client.post("/api/v1/databases", json={"name": "two", "engine": "redis"}, headers=h)
    assert over.status_code == 402
    monkeypatch.setattr(get_settings(), "enable_provider_actions", False)
    blocked = client.post("/api/v1/databases", json={"name": "three", "engine": "redis"}, headers=h)
    assert blocked.status_code == 403
    bad = client.post("/api/v1/databases", json={"name": "Bad_Name", "engine": "redis"}, headers=h)
    assert bad.status_code in {403, 422}


def test_backup_restore_and_delete(client, engine_fakes):
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    db = client.post("/api/v1/databases", json={"name": "blog-db", "engine": "postgres"}, headers=h).json()
    base = f"/api/v1/databases/{db['id']}"

    started = client.post(f"{base}/backups", headers=h)
    assert started.status_code == 202, started.text
    backups = _wait(client, f"{base}/backups", h, lambda b: b and b[0]["status"] != "running")
    backup = backups[0]
    assert backup["status"] == "ok" and backup["size_bytes"] > 0 and backup["trigger"] == "manual"
    files = list(Path(engine_fakes["backup_dir"]).rglob("*.sql.gz"))
    assert len(files) == 1 and gzip.decompress(files[0].read_bytes()) == DUMP

    restore = client.post(f"{base}/backups/{backup['id']}/restore", headers=h)
    assert restore.status_code == 202, restore.text
    before, restored = _wait(client, f"{base}/backups", h, lambda b: b[-1]["restore_status"] == "ok")
    assert restored["id"] == backup["id"] and before["trigger"] == "before_restore"
    (project, script, data, finished), = engine_fakes["restored"]
    assert DUMP in data and script.startswith("psql")
    assert finished == 2, "what was there is backed up before it is replaced"
    assert not list(Path(engine_fakes["backup_dir"]).rglob("restore.gz"))

    removed = client.delete(base, headers=h)
    assert removed.status_code == 200
    assert engine_fakes["removed"] == [(project, True)]
    assert not list(Path(engine_fakes["backup_dir"]).rglob("*.sql.gz"))
    assert client.get(base, headers=h).status_code == 404


def test_nothing_is_restored_when_what_is_there_cant_be_backed_up(client, engine_fakes):
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    db = client.post("/api/v1/databases", json={"name": "blog-db", "engine": "mysql"}, headers=h).json()
    url = f"/api/v1/databases/{db['id']}/backups"
    client.post(url, headers=h)
    [backup] = _wait(client, url, h, lambda b: b and b[0]["status"] == "ok")
    engine_fakes["fail_dump"] = True
    client.post(f"{url}/{backup['id']}/restore", headers=h)
    before, restored = _wait(client, url, h, lambda b: b[-1]["restore_status"] not in ("", "running"))
    assert before["status"] == "error" and restored["restore_status"] == "error"
    assert restored["restore_error"].startswith("The backup before the restore failed, so nothing was changed: ")
    assert engine_fakes["restored"] == []


def test_failed_backup_is_recorded_and_redis_has_no_backups(client, engine_fakes):
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    engine_fakes["fail_dump"] = True
    db = client.post("/api/v1/databases", json={"name": "blog-db", "engine": "mariadb"}, headers=h).json()
    client.post(f"/api/v1/databases/{db['id']}/backups", headers=h)
    backups = _wait(
        client, f"/api/v1/databases/{db['id']}/backups", h,
        lambda b: b and b[0]["status"] != "running",
    )
    assert backups[0]["status"] == "error" and "connection refused" in backups[0]["error"]
    restore = client.post(f"/api/v1/databases/{db['id']}/backups/{backups[0]['id']}/restore", headers=h)
    assert restore.status_code == 409

    cache = client.post("/api/v1/databases", json={"name": "cache", "engine": "redis"}, headers=h).json()
    assert cache["supports_backup"] is False and cache["backup_cron"] == ""
    assert client.post(f"/api/v1/databases/{cache['id']}/backups", headers=h).status_code == 422
    assert client.patch(
        f"/api/v1/databases/{cache['id']}", json={"backup_cron": "0 * * * *"}, headers=h
    ).status_code == 422


def test_schedule_update_and_scheduled_backups_prune(client, engine_fakes):
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    db = client.post("/api/v1/databases", json={"name": "blog-db", "engine": "postgres"}, headers=h).json()
    base = f"/api/v1/databases/{db['id']}"
    assert client.patch(base, json={"backup_cron": "nope"}, headers=h).status_code == 422
    updated = client.patch(base, json={"backup_cron": "0 3 * * *", "backup_keep": 2}, headers=h)
    assert updated.json()["backup_keep"] == 2

    async def scheduled_round(minute: int) -> None:
        # Also when the scheduler comes late, and then once.
        minutes = [datetime(2026, 11, 13, 3, m, tzinfo=UTC) for m in range(minute + 1)]
        assert await run_scheduled_backups(*minutes) == 1
        for _ in range(200):
            async with session_scope() as session:
                running = await session.scalar(
                    select(DatabaseBackup).where(DatabaseBackup.status == "running")
                )
            if running is None:
                return
            await asyncio.sleep(0.01)

    async def rounds() -> list[DatabaseBackup]:
        for minute in range(3):
            await scheduled_round(minute)
            await asyncio.sleep(1.05)  # distinct timestamps in the file name
        assert await run_scheduled_backups(datetime(2026, 11, 13, 4, 0, tzinfo=UTC)) == 0
        await asyncio.sleep(0.2)  # let the last prune finish
        async with session_scope() as session:
            return list((await session.scalars(select(DatabaseBackup))).all())

    kept = asyncio.run(rounds())
    assert len(kept) == 2 and {b.trigger for b in kept} == {"scheduled"}
    assert len(list(Path(engine_fakes["backup_dir"]).rglob("*.sql.gz"))) == 2


def test_deploys_join_the_tenant_network_only_with_a_database(client, engine_fakes):
    from app.modules.deploys.taking_over import TakingOver
    from app.modules.deploys.tools import Tools

    tenant_id = asyncio.run(_seed("acme"))
    taking_over = TakingOver(Tools())
    assert asyncio.run(taking_over._tenant_network(tenant_id)) == ""

    async def add_db() -> None:
        async with session_scope() as session:
            session.add(
                ManagedDatabase(
                    tenant_id=tenant_id, name="blog-db", engine="postgres", version="17",
                    project="tdb-test",
                )
            )

    asyncio.run(add_db())
    assert asyncio.run(taking_over._tenant_network(tenant_id)) == tenant_network_name(tenant_id)


def test_service_status_survives_docker_outage(client, engine_fakes, monkeypatch):
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    client.post("/api/v1/databases", json={"name": "blog-db", "engine": "postgres"}, headers=h)

    async def down(self):
        raise DockerEngineError(message="Docker is not available", code=503)

    monkeypatch.setattr(DockerEngine, "list_stacks", down)
    listed = client.get("/api/v1/databases", headers=h).json()
    assert listed[0]["status"] == "unknown"
    assert DatabasesService  # imported for the module's public surface


def test_second_backup_while_running_is_409(client, engine_fakes):
    """While one backup runs, neither another backup nor a restore starts."""
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    db = client.post("/api/v1/databases", json={"name": "shop-db", "engine": "postgres"}, headers=h).json()
    client.post(f"/api/v1/databases/{db['id']}/backups", headers=h)
    done = _wait(client, f"/api/v1/databases/{db['id']}/backups", h, lambda b: b and b[0]["status"] == "ok")

    async def still_running() -> None:
        async with session_scope() as session:
            owner = await session.get(ManagedDatabase, db["id"])
            session.add(DatabaseBackup(database_id=db["id"], tenant_id=owner.tenant_id))

    asyncio.run(still_running())
    again = client.post(f"/api/v1/databases/{db['id']}/backups", headers=h)
    assert again.status_code == 409
    assert again.json()["detail"] == "A backup or restore is already running for this database."
    restore = client.post(f"/api/v1/databases/{db['id']}/backups/{done[0]['id']}/restore", headers=h)
    assert restore.status_code == 409


def test_pages_still_open_when_docker_hangs(client, engine_fakes, monkeypatch):
    """A Docker that never answers is the same as one that is down: the state is unknown."""
    import app.services.docker_engine as docker_engine

    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    db = client.post("/api/v1/databases", json={"name": "blog-db", "engine": "postgres"}, headers=h).json()
    real_docker = DockerEngine._docker

    async def hangs(self, *args, **kwargs):
        if args[:2] == ("compose", "ls"):
            await asyncio.sleep(60)
        return await real_docker(self, *args, **kwargs)

    monkeypatch.setattr(DockerEngine, "_docker", hangs)
    monkeypatch.setattr(DockerEngine, "list_stacks", REAL_LIST_STACKS)
    monkeypatch.setattr(docker_engine, "LIST_STACKS_SECONDS", 0.1, raising=False)
    started = time.monotonic()
    assert client.get(f"/api/v1/databases/{db['id']}", headers=h).json()["status"] == "unknown"
    assert time.monotonic() - started < 5


def test_a_template_app_cant_be_connected(client, engine_fakes):
    """Its variables can't be changed or used, so a reference would only stand in the way of moves."""
    from app.models.deployment import BUILDER_TEMPLATE, Deployment

    tenant_id = asyncio.run(_seed("acme", app="wordpress"))

    async def installed() -> None:
        async with session_scope() as session:
            session.add(Deployment(tenant_id=tenant_id, project="wordpress", builder=BUILDER_TEMPLATE))

    asyncio.run(installed())
    h = _headers(client, "acme")
    db = client.post("/api/v1/databases", json={"name": "wp-db", "engine": "mysql"}, headers=h).json()
    r = client.post(f"/api/v1/databases/{db['id']}/link", json={"project": "wordpress"}, headers=h)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == (
        "Only an app deployed from Git can be connected: wordpress came from a template."
    )


def test_a_database_made_outside_a_project_is_in_its_environments_schedule(client, engine_fakes):
    """The index files it under Databases, Production: the schedule there must reach it."""
    asyncio.run(_seed("acme"))
    h = _headers(client, "acme")
    db = client.post("/api/v1/databases", json={"name": "old-db", "engine": "postgres"}, headers=h).json()
    services = {a["name"]: a for a in client.get("/api/v1/teams/acme/apps", headers=h).json()}
    env = services["old-db"]["environment"]["id"]

    listed = client.get("/api/v1/databases/schedule", params={"environment_id": env}, headers=h).json()
    assert [d["name"] for d in listed["databases"]] == ["old-db"]
    saved = client.patch(
        "/api/v1/databases/schedule", params={"environment_id": env}, headers=h,
        json={"time": "02:15", "days": 10},
    )
    assert saved.status_code == 200, saved.text
    assert client.get(f"/api/v1/databases/{db['id']}", headers=h).json()["backup_cron"] == "15 2 * * *"
