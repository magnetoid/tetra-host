"""Coolify → engine importer: plan / stage / cutover / rollback against a fake Docker host."""

import asyncio
import json
import subprocess
import uuid

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.config import get_settings
from app.db.session import close_db, init_db, session_scope
from app.models import AuditEvent, Deployment, ImportRun, Tenant, TenantResource
from app.models.import_run import (
    IMPORT_CUTTING_OVER,
    IMPORT_FAILED,
    IMPORT_FINALIZED,
    IMPORT_FINALIZING,
    IMPORT_LIVE,
    IMPORT_PLANNED,
    IMPORT_ROLLED_BACK,
    IMPORT_ROLLING_BACK,
    IMPORT_STAGED,
    IMPORT_STAGING,
)
from app.modules.importers import service as importers
from app.modules.importers.compose import MADE_BY
from app.modules.importers.host import COPY_FILES, HostOps
from app.modules.importers.service import STAGE_PORT_OFFSET, CoolifyImporter, ImporterError
from app.services.deployment_history import remove_app_data
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.placement import ensure_stack_name_free
from app.services.quota import Allocation, QuotaService
from app.services.secrets import decrypt
from tests.test_importer_compose import ENV, SOURCE, UUID

# What answers on each published port while a stack is up.
ANSWERS = {9140: "http:200", 9141: "http:404", 9146: "tcp"}


class FakeHost:
    """Just enough of `docker` for the importer: files, volumes, images, compose stacks."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.volumes = {f"{UUID}_mtio-postgres-data"}
        self.made_by: dict[str, str] = {}
        self.marks: dict[str, str] = {}  # The import run that a stack's containers or a volume are from.
        self.silent = False
        self.images = {f"{UUID}_mtio-web:abc123", f"{UUID}_mtio-mailer:abc123", "kong:2.8.1"}
        self.running = {UUID}
        self.containers = {UUID}  # Of stacks that run and of those that are stopped.
        self.stacks: dict[str, str] = {}
        self.fail_up: set[str] = set()
        self.fail_start = False
        self.helpers: set[str] = set()

    source = SOURCE.replace("supabase/postgres:15.1.0.147", "example/data:1").replace(
        "/var/lib/postgresql/data", "/var/lib/example/data",
    )

    async def __call__(self, argv, stdin, env):
        args = argv[1:]
        self.calls.append(args)
        if args[:2] == ["run", "--rm"]:
            if "cat" in args:
                target = args[-1]
                if target.endswith("docker-compose.yaml"):
                    return 0, self.source, ""
                if target.endswith(".env"):
                    return 0, ENV, ""
                return 1, "", "no such file"
            if "du" in args:
                return 0, "64\t/v\n", ""
            return 0, "", ""
        if self.silent and (args[0] == "ps" or args[:2] == ["volume", "ls"]):
            return 1, "", "Cannot connect to the Docker daemon"
        if args[0] == "ps" and MADE_BY in args[-1]:
            return 0, "".join(f"{name}\t{self.marks.get(name, '')}\n" for name in self.containers), ""
        if args[0] == "ps":
            return 0, "\n".join(self.helpers), ""
        if args[:2] == ["rm", "--force"]:
            self.helpers -= set(args[2:])
            return 0, "", ""
        if args[:2] == ["volume", "ls"]:
            return 0, "".join(
                f"{name}\t{self.made_by.get(name, '')}\t{self.marks.get(name, '')}\n" for name in self.volumes
            ), ""
        if args[:2] == ["volume", "inspect"]:
            return (0, "[]", "") if args[2] in self.volumes else (1, "", "no such volume")
        if args[:2] == ["volume", "create"]:
            name = args[-1]
            if name not in self.volumes:  # Docker leaves one that is there as it is.
                self.volumes.add(name)
                self.marks[name] = args[3].removeprefix(f"{MADE_BY}=")
            return 0, name, ""
        if args[:2] == ["volume", "rm"]:
            if any(args[2] in stack for stack in self.stacks.values()):
                return 1, "", "volume is in use"
            self.volumes.discard(args[2])
            self.marks.pop(args[2], None)
            return 0, "", ""
        if args[:2] == ["image", "inspect"]:
            return (0, "sha256:x", "") if args[-1] in self.images else (1, "", "no such image")
        if args[0] == "tag":
            self.images.add(args[2])
            return 0, "", ""
        if args[0] == "compose":
            project, verb = args[2], args[3]
            if verb == "-f":  # compose -p X -f - up -d
                if project in self.fail_up:
                    return 1, "", "boom"
                self.stacks[project] = stdin
                [self.marks[project]] = {
                    svc["labels"][MADE_BY] for svc in yaml.safe_load(stdin)["services"].values()
                }
                self.running.add(project)
                self.containers.add(project)
            elif verb == "stop":
                self.running.discard(project)
            elif verb == "start" and self.fail_start:
                return 1, "", "no such container"
            elif verb == "start":
                self.running.add(project)
            elif verb == "down":
                self.running.discard(project)
                self.containers.discard(project)
                self.stacks.pop(project, None)
                self.marks.pop(project, None)
            return 0, "", ""
        return 1, "", f"unexpected docker call {args}"

    async def probe(self, port: int) -> str:
        base = port - STAGE_PORT_OFFSET if port >= STAGE_PORT_OFFSET else port
        if base not in ANSWERS:
            return "closed"
        if port >= STAGE_PORT_OFFSET:
            up = "mtio-staging" in self.running
        else:
            up = UUID in self.running or "mtio" in self.running
        return ANSWERS[base] if up else "closed"


async def _no_sleep(_: float) -> None:
    return None


def _importer(fake: FakeHost) -> CoolifyImporter:
    return CoolifyImporter(
        engine=DockerEngine(runner=fake),
        probe=fake.probe,
        sleep=_no_sleep,
        stacks_dir="/srv/stacks",
        wait_seconds=0.05,
        poll_seconds=0,
    )


async def _tenant_id() -> str:
    await init_db()
    async with session_scope() as session:
        tenant = Tenant(name="Platform", slug=f"platform-{uuid.uuid4().hex[:8]}", status="active")
        session.add(tenant)
        await session.flush()
        return tenant.id


async def _plan(importer: CoolifyImporter, tenant_id: str, **kwargs) -> str:
    async with session_scope() as session:
        run = await importer.plan(
            session, tenant_id=tenant_id, actor="ops@example.com",
            app_uuid=UUID, project="mtio", **kwargs,
        )
        return run.id


async def _act(importer: CoolifyImporter, tenant_id: str, run_id: str, action: str) -> None:
    async with session_scope() as session:
        await importer.request(
            session, tenant_id=tenant_id, actor="ops@example.com", run_id=run_id, action=action
        )
    await importer.execute(run_id, action)


async def _run(run_id: str) -> ImportRun:
    async with session_scope() as session:
        run = await session.get(ImportRun, run_id)
        session.expunge(run)
        return run


@pytest.fixture
def actions_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)


def test_plan_records_summary_and_encrypts_source(actions_on):
    fake = FakeHost()

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(_importer(fake), tenant_id)
        run = await _run(run_id)
        async with session_scope() as session:
            audit = await session.scalar(select(AuditEvent).where(AuditEvent.action == "import.plan"))
        assert audit is not None and audit.tenant_id == tenant_id
        await close_db()
        return run, audit

    run, audit = asyncio.run(main())
    assert run.state == IMPORT_PLANNED
    s = run.summary
    assert s["stage_exclude"] == ["mtio-mailer"]
    assert s["image_overrides"]["mtio-web"] == "mtio-mtio-web:imported-abc123"
    assert {p["host_port"] for p in s["ports"]} == {9140, 9141, 9146}
    assert s["volumes"][0]["target"] == "mtio_mtio-postgres-data"
    assert s["volumes"][0]["stage_target"] == "mtio-staging_mtio-postgres-data"
    assert s["binds"] == ["init.sql", "scripts/kong.yml"]
    # Secrets never land in the readable summary, only in the encrypted blob.
    assert "p@ss$word" not in json.dumps(s)
    assert json.loads(decrypt(run.secret_blob))["env"] == ENV
    assert audit is not None and audit.target == "mtio"


def test_plan_rejects_missing_image_and_volume(actions_on):
    async def main(fake):
        tenant_id = await _tenant_id()
        try:
            await _plan(_importer(fake), tenant_id)
        finally:
            await close_db()

    no_image = FakeHost()
    no_image.images.discard(f"{UUID}_mtio-web:abc123")
    with pytest.raises(ImporterError, match="not on this host"):
        asyncio.run(main(no_image))
    no_volume = FakeHost()
    no_volume.volumes.clear()
    with pytest.raises(ImporterError, match="does not exist"):
        asyncio.run(main(no_volume))


def test_stage_then_cutover_then_rollback(actions_on):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)

        await _act(importer, tenant_id, run_id, "stage")
        staged = await _run(run_id)
        assert staged.state == IMPORT_STAGED, staged.log
        assert "mtio-mailer" not in yaml.safe_load(fake.stacks["mtio-staging"])["services"]
        assert "127.0.0.1:19140:80" in fake.stacks["mtio-staging"]
        assert UUID in fake.running  # live app untouched by the trial copy

        await _act(importer, tenant_id, run_id, "cutover")
        live = await _run(run_id)
        assert live.state == IMPORT_LIVE, live.log
        assert UUID not in fake.running and "mtio" in fake.running
        assert "mtio-mailer" in yaml.safe_load(fake.stacks["mtio"])["services"]  # the real stack keeps its worker
        assert "mtio-staging" not in fake.stacks  # trial copy removed
        assert "mtio-staging_mtio-postgres-data" not in fake.volumes
        async with session_scope() as session:
            resource = await session.scalar(
                select(TenantResource).where(TenantResource.external_id == "mtio")
            )
            deployment = await session.scalar(
                select(Deployment).where(Deployment.project == "mtio")
            )
        assert resource is not None and resource.tenant_id == tenant_id
        assert deployment is not None and deployment.builder == "import"

        await _act(importer, tenant_id, run_id, "rollback")
        back = await _run(run_id)
        async with session_scope() as session:
            gone = await session.scalar(
                select(TenantResource).where(TenantResource.external_id == "mtio")
            )
        await close_db()
        return back, gone

    back, gone = asyncio.run(main())
    assert back.state == IMPORT_ROLLED_BACK, back.log
    assert UUID in fake.running and "mtio" not in fake.running
    assert gone is None
    # Volumes were copied cold during cutover: the source stack was stopped first.
    stop_at = fake.calls.index(["compose", "-p", UUID, "stop"])
    copy_at = max(
        i for i, c in enumerate(fake.calls)
        if c[:2] == ["volume", "create"] and c[-1] == "mtio_mtio-postgres-data"
    )
    assert stop_at < copy_at


@pytest.mark.parametrize("name", ["mtio_mtio-postgres-data", "mtio-staging_mtio-postgres-data"])
@pytest.mark.parametrize("label", ["", "mtio_mtio"])
def test_plan_refuses_to_write_over_a_volume(actions_on, name, label):
    """The copy empties the volume it goes to."""
    fake = FakeHost()
    fake.volumes.add(name)
    fake.made_by[name] = label

    async def main():
        try:
            with pytest.raises(ImporterError) as refused:
                await _plan(_importer(fake), await _tenant_id())
            return refused.value
        finally:
            await close_db()

    error = asyncio.run(main())
    assert (error.status_code, error.message) == (409, "The name 'mtio' is taken. Choose another name.")


@pytest.mark.parametrize("action, name", [("stage", "mtio-staging"), ("cutover", "mtio")])
def test_what_came_between_is_left_alone(actions_on, action, name):
    """Somebody made an app of that name after the import was planned."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        if action == "cutover":
            await _act(importer, tenant_id, run_id, "stage")
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id=tenant_id, provider="docker", resource_type="app", external_id=name, display_name=name,
            ))
        before = len(fake.calls)
        await _act(importer, tenant_id, run_id, action)
        run = await _run(run_id)
        await close_db()
        return run, fake.calls[before:]

    run, calls = asyncio.run(main())
    assert f"The name '{name}' is taken" in run.error, run.log
    assert not any(c[:2] == ["volume", "create"] or name in c for c in calls), calls
    assert UUID in fake.running


def test_the_same_app_can_be_imported_again(actions_on):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        for action in ("stage", "cutover", "rollback"):
            await _act(importer, tenant_id, run_id, action)
        assert "mtio_mtio-postgres-data" in fake.volumes
        again = await _run(await _plan(importer, tenant_id))
        await close_db()
        return again

    assert asyncio.run(main()).state == IMPORT_PLANNED


def test_failed_cutover_restores_coolify(actions_on):
    fake = FakeHost()
    fake.fail_up.add("mtio")
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        await _act(importer, tenant_id, run_id, "stage")
        await _act(importer, tenant_id, run_id, "cutover")
        run = await _run(run_id)
        await close_db()
        return run

    run = asyncio.run(main())
    assert run.state == IMPORT_FAILED
    assert "rolled back to Coolify" in run.error
    assert UUID in fake.running and "mtio" not in fake.running


def test_mounted_files_are_copied_again_once_coolify_stopped(actions_on):
    """What was written since the trial counts, and the trial doesn't write into the real files."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        await _act(importer, tenant_id, run_id, "stage")
        await _act(importer, tenant_id, run_id, "cutover")
        run = await _run(run_id)
        await close_db()
        return run

    run = asyncio.run(main())
    assert run.state == IMPORT_LIVE, run.log
    copies = {
        arg: at for at, call in enumerate(fake.calls) if COPY_FILES in call
        for arg in call if arg.endswith("/files:/dst")
    }
    assert list(copies) == ["/srv/stacks/mtio-staging/files:/dst", "/srv/stacks/mtio/files:/dst"]
    assert copies["/srv/stacks/mtio/files:/dst"] > fake.calls.index(["compose", "-p", UUID, "stop"])
    assert any(call[-3:] == ["rm", "-rf", "/dst/mtio-staging"] for call in fake.calls)


def test_a_folder_copied_again_holds_what_is_there_now(tmp_path):
    source, target = tmp_path / "src", tmp_path / "dst"
    (source / "data").mkdir(parents=True)
    target.mkdir()
    script = COPY_FILES.replace("/src/", f"{source}/").replace("/dst/", f"{target}/")

    def copy() -> dict[str, str]:
        subprocess.run(["sh", "-c", script, "sh", "data", "conf/app.ini"], check=True)
        return {str(f.relative_to(target)): f.read_text() for f in target.rglob("*") if f.is_file()}

    (source / "conf").mkdir()
    (source / "conf" / "app.ini").write_text("a")
    (source / "data" / "old").write_text("old")
    (source / "data" / ".hidden").write_text("1")
    assert copy() == {"conf/app.ini": "a", "data/old": "old", "data/.hidden": "1"}

    (source / "conf" / "app.ini").write_text("b")
    (source / "data" / "old").unlink()
    (source / "data" / "new").write_text("new")
    assert copy() == {"conf/app.ini": "b", "data/new": "new", "data/.hidden": "1"}


async def _restarted(importer: CoolifyImporter, run_id: str, state: str) -> ImportRun:
    """The run as the panel finds it when it starts, and what it makes of it."""
    async with session_scope() as session:
        (await session.get(ImportRun, run_id)).state = state
    await importers.recover_interrupted(importer)
    await asyncio.gather(*importers._background_tasks)
    return await _run(run_id)


@pytest.mark.parametrize("starts", [True, False])
def test_a_cutover_cut_off_by_a_restart_goes_back_to_coolify(actions_on, starts):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        await _act(importer, tenant_id, run_id, "stage")
        fake.running.discard(UUID)
        fake.running.add("mtio")
        fake.containers.add("mtio")
        fake.marks["mtio"] = run_id
        fake.helpers = {"tetra-import-0123"}
        fake.fail_start = not starts
        run = await _restarted(importer, run_id, IMPORT_CUTTING_OVER)
        served = set(fake.running)
        fake.fail_start = False
        fake.running.add(UUID)
        await _act(importer, tenant_id, run_id, "cutover")
        again = await _run(run_id)
        await close_db()
        return run, served, again

    run, served, again = asyncio.run(main())
    assert run.state == IMPORT_FAILED and "mtio" not in served
    if starts:
        assert run.error == "The panel restarted during the cutover. Coolify serves the app again."
        assert UUID in served
    else:
        assert "Start them by hand. no such container" in run.error
    assert fake.helpers == set(), "a copy from before could write into the next one"
    assert again.state == IMPORT_LIVE, again.log


@pytest.mark.parametrize("state, then", [
    (IMPORT_STAGING, IMPORT_FAILED), (IMPORT_FINALIZING, IMPORT_LIVE),
])
def test_what_a_restart_cut_off_can_be_asked_for_again(actions_on, state, then):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        for action in ("stage", "cutover") if state == IMPORT_FINALIZING else ():
            await _act(importer, team, run_id, action)
        before = set(fake.running)
        run = await _restarted(importer, run_id, state)
        await close_db()
        return run, before

    run, before = asyncio.run(main())
    assert (run.state, run.error) == (then, "The panel restarted before this was done. Start it again.")
    assert fake.running == before


@pytest.mark.parametrize("starts", [True, False])
def test_a_rollback_cut_off_by_a_restart_is_brought_to_its_end(actions_on, starts):
    """Called live again, it could be finalized while Coolify serves, which removes Coolify's containers."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        await _act(importer, tenant_id, run_id, "stage")
        await _act(importer, tenant_id, run_id, "cutover")
        assert (await _run(run_id)).state == IMPORT_LIVE
        fake.fail_start = not starts
        run = await _restarted(importer, run_id, IMPORT_ROLLING_BACK)
        served = set(fake.running)
        await close_db()
        return run, served

    run, served = asyncio.run(main())
    if starts:
        assert (run.state, run.error) == (IMPORT_ROLLED_BACK, "")
        assert UUID in served and "mtio" not in served
    else:
        assert run.state == IMPORT_FAILED and "no such container" in run.error


def test_cutover_refuses_when_source_not_serving(actions_on):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        await _act(importer, tenant_id, run_id, "stage")
        fake.running.discard(UUID)
        await _act(importer, tenant_id, run_id, "cutover")
        run = await _run(run_id)
        await close_db()
        return run

    run = asyncio.run(main())
    assert run.state == IMPORT_FAILED
    assert "not serving HTTP" in run.error
    assert ["compose", "-p", UUID, "stop"] not in fake.calls


def test_actions_need_provider_actions_and_valid_state(monkeypatch):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        errors = []
        monkeypatch.setattr(get_settings(), "enable_provider_actions", False)
        try:
            await _act(importer, tenant_id, run_id, "stage")
        except ImporterError as exc:
            errors.append(exc.status_code)
        monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
        for action in ("cutover", "rollback"):
            try:
                await _act(importer, tenant_id, run_id, action)
            except ImporterError as exc:
                errors.append(exc.status_code)
        await close_db()
        return errors

    assert asyncio.run(main()) == [403, 409, 409]


def test_api_is_platform_admin_only(client: TestClient):
    anonymous = client.get("/api/v1/importers/runs")
    assert anonymous.status_code == 401
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "supersecurepassword"},
    )
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    listed = client.get("/api/v1/importers/runs", headers=headers)
    assert listed.status_code == 200, listed.text
    assert listed.json() == []
    bad = client.post(
        "/api/v1/importers/coolify", headers=headers, json={"app_uuid": "NOT A UUID", "project": "x"}
    )
    assert bad.status_code == 422


def test_never_built_worker_is_left_out_of_both_stacks(actions_on):
    fake = FakeHost()
    fake.images.discard(f"{UUID}_mtio-mailer:abc123")  # Coolify never built it
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        planned = await _run(run_id)
        await _act(importer, tenant_id, run_id, "stage")
        await _act(importer, tenant_id, run_id, "cutover")
        live = await _run(run_id)
        await close_db()
        return planned, live

    planned, live = asyncio.run(main())
    assert planned.summary["skip"] == ["mtio-mailer"]
    assert planned.summary["stage_exclude"] == []
    assert "mtio-mailer" not in planned.summary["image_overrides"]
    assert any("never built" in w for w in planned.summary["warnings"])
    assert live.state == IMPORT_LIVE, live.log
    assert "mtio-mailer" not in yaml.safe_load(fake.stacks["mtio"])["services"]


def test_finalize_removes_the_source_and_ends_rollback(actions_on):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        await _act(importer, tenant_id, run_id, "stage")
        await _act(importer, tenant_id, run_id, "cutover")
        await _act(importer, tenant_id, run_id, "finalize")
        done = await _run(run_id)
        refused = []
        for action in ("rollback", "cutover", "stage", "finalize"):
            try:
                await _act(importer, tenant_id, run_id, action)
            except ImporterError as exc:
                refused.append(exc.status_code)
        await close_db()
        return done, refused

    done, refused = asyncio.run(main())
    assert done.state == IMPORT_FINALIZED, done.log
    # The Coolify stack is taken down without --volumes; the engine copy keeps running.
    assert ["compose", "-p", UUID, "down", "--remove-orphans"] in fake.calls
    assert "mtio" in fake.running
    assert "kept the Coolify volumes" in done.log
    assert refused == [409, 409, 409, 409]


def test_failed_finalize_leaves_the_import_live(actions_on):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        tenant_id = await _tenant_id()
        run_id = await _plan(importer, tenant_id)
        await _act(importer, tenant_id, run_id, "stage")
        await _act(importer, tenant_id, run_id, "cutover")
        fake.running.discard("mtio")  # the engine copy stopped answering
        await _act(importer, tenant_id, run_id, "finalize")
        after = await _run(run_id)
        await close_db()
        return after

    after = asyncio.run(main())
    assert after.state == IMPORT_LIVE, after.log
    assert "did not come up" in after.error
    assert not any(c[:4] == ["compose", "-p", UUID, "down"] for c in fake.calls)



# ── Whose the names are ──────────────────────────────────────────────────

TAKEN = "The name 'mtio' is taken. Choose another name."


async def _new_app(tenant_id: str, project: str, **deployment) -> None:
    async with session_scope() as session:
        session.add(TenantResource(
            tenant_id=tenant_id, provider="docker", resource_type="app", external_id=project, display_name=project,
        ))
        session.add(Deployment(
            tenant_id=tenant_id, project=project, status="ready", **({"builder": "nixpacks"} | deployment),
        ))


async def _set(run_id: str, **values) -> None:
    async with session_scope() as session:
        run = await session.get(ImportRun, run_id)
        for name, value in values.items():
            setattr(run, name, value)


async def _app_removed(tenant_id: str, project: str) -> None:
    async with session_scope() as session:
        await session.execute(delete(TenantResource).where(TenantResource.external_id == project))
        await remove_app_data(session, tenant_id, project)


def _off_the_server(fake: FakeHost) -> None:
    """What the removal of the app with its data does there."""
    fake.running.discard("mtio")
    fake.containers.discard("mtio")
    fake.stacks.pop("mtio", None)
    fake.volumes.discard("mtio_mtio-postgres-data")
    for name in ("mtio", "mtio_mtio-postgres-data"):
        fake.marks.pop(name, None)


async def _why_not(tenant_id: str, name: str) -> str:
    """What a new app of this name is told, before its place in the plan is taken and then too."""
    said = []
    for ask in (
        lambda session: ensure_stack_name_free(session, tenant_id, name, verb="deployed"),
        lambda session: QuotaService(session, tenant_id).check_and_reserve(name, Allocation(0, 0, 0), name),
    ):
        try:
            async with session_scope() as session:
                await ask(session)
                await session.rollback()
            said.append("")
        except DockerEngineError as exc:
            said.append(exc.message)
    assert said[0] == said[1]
    return said[0]


@pytest.mark.parametrize("state, held", [
    (IMPORT_PLANNED, ()),
    (IMPORT_STAGING, ("mtio-staging",)),
    (IMPORT_STAGED, ("mtio-staging",)),
    (IMPORT_CUTTING_OVER, ("mtio", "mtio-staging")),
    (IMPORT_ROLLING_BACK, ("mtio",)),
    (IMPORT_ROLLED_BACK, ()),
    (IMPORT_FAILED, ()),
    (IMPORT_LIVE, ()),
    (IMPORT_FINALIZED, ()),
])
def test_nobody_gets_the_names_of_a_running_import(actions_on, state, held):
    """Its app gets a record only once it is live. What has gone to an end holds nothing: what is left
    of it is on the server, which is asked too."""
    async def main():
        team, other = await _tenant_id(), await _tenant_id()
        run_id = await _plan(_importer(FakeHost()), team)
        await _set(run_id, state=state)
        said = {name: [await _why_not(t, name) for t in (team, other)] for name in ("mtio", "mtio-staging")}
        await close_db()
        return said

    for name, answers in asyncio.run(main()).items():
        assert answers == [f"The name '{name}' is taken. Choose another name." if name in held else ""] * 2


def test_a_step_of_an_import_waits_for_its_turn(actions_on, monkeypatch):
    """Whoever takes a name at the same moment sees that it is held, or the import sees their app."""
    fake, turns = FakeHost(), []
    wait = QuotaService.wait_turn

    async def counted(self):
        await wait(self)
        async with session_scope() as session:
            turns.append(await session.scalar(select(ImportRun.state)))

    monkeypatch.setattr(QuotaService, "wait_turn", counted)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(_importer(fake), team)
        await _act(_importer(fake), team, run_id, "stage")
        await close_db()

    asyncio.run(main())
    assert turns == [IMPORT_PLANNED]


@pytest.mark.parametrize("name", ["mtio", "mtio-staging", "mtio_mtio-postgres-data"])
def test_an_import_takes_only_what_it_made_itself(actions_on, name):
    fake = FakeHost()
    (fake.volumes if "_" in name else fake.containers).add(name)

    async def main():
        team, other = await _tenant_id(), await _tenant_id()
        importer = _importer(fake)

        async def refused() -> str:
            try:
                await _plan(importer, team)
            except ImporterError as exc:
                return f"{exc.status_code} {exc.message}"
            return ""

        said = {"nobody's": await refused()}
        for whose, run in {
            "the team's own": {},
            "another team's": {"tenant_id": other},
            "from another app": {"source_ref": "other00"},
            "under another name": {"project": "shop"},
            # The app was live then and could be removed, and its data be kept.
            "finalized": {"state": IMPORT_FINALIZED},
            "ended": {"state": "ended"},
        }.items():
            async with session_scope() as session:
                before = ImportRun(**(
                    {"tenant_id": team, "source_ref": UUID, "project": "mtio", "state": IMPORT_ROLLED_BACK} | run
                ))
                session.add(before)
            fake.marks[name] = before.id
            said[whose] = await refused()
        await close_db()
        return said

    said = asyncio.run(main())
    assert said.pop("the team's own") == ""
    assert set(said.values()) == {f"409 {TAKEN}"}, said


@pytest.mark.parametrize("action, name", [("stage", "mtio-staging"), ("stage", "mtio"), ("cutover", "mtio")])
def test_a_stack_that_came_after_the_plan_is_left_alone(actions_on, action, name):
    """Somebody started it by hand. A plan holds nothing, and may be old."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        if action == "cutover":
            await _act(importer, team, run_id, "stage")
        fake.running.add(name)
        fake.containers.add(name)
        before = len(fake.calls)
        await _act(importer, team, run_id, action)
        run = await _run(run_id)
        # Going back is offered now, and there is nothing to go back from.
        await _act(importer, team, run_id, "rollback")
        await close_db()
        return run, fake.calls[before:]

    run, calls = asyncio.run(main())
    assert run.state == IMPORT_FAILED and "is taken" in run.error, run.log
    assert name in fake.running and UUID in fake.running
    assert not any(name in call or call[:2] == ["volume", "create"] for call in calls), calls


def test_an_import_asks_a_server_that_answers(actions_on):
    fake = FakeHost()
    fake.silent = True

    async def main():
        with pytest.raises(ImporterError) as refused:
            await _plan(_importer(fake), await _tenant_id())
        await close_db()
        return refused.value

    assert "Could not look at what the server has" in asyncio.run(main()).message


def test_an_import_never_gets_a_name_the_panel_clears_away(actions_on):
    async def main():
        team = await _tenant_id()
        async with session_scope() as session:
            with pytest.raises(ImporterError) as refused:
                await _importer(FakeHost()).plan(
                    session, tenant_id=team, actor="ops@example.com", app_uuid=UUID, project="tetra-import-shop",
                )
        await close_db()
        return refused.value

    assert asyncio.run(main()).status_code == 422


def test_what_the_import_of_another_app_left_is_not_written_over(actions_on):
    """What was written on the engine before its rollback is only in there."""
    fake = FakeHost()
    fake.volumes.add("mtio_mtio-postgres-data")

    async def main():
        team = await _tenant_id()
        async with session_scope() as session:
            session.add(ImportRun(tenant_id=team, source_ref="other00", project="mtio", state=IMPORT_ROLLED_BACK))
        with pytest.raises(ImporterError) as refused:
            await _plan(_importer(fake), team)
        await close_db()
        return refused.value

    assert asyncio.run(main()).message == TAKEN


@pytest.mark.parametrize("action, volume", [
    ("stage", "mtio-staging_mtio-postgres-data"), ("cutover", "mtio_mtio-postgres-data"),
])
def test_a_volume_an_app_made_meanwhile_is_not_written_over(actions_on, action, volume):
    """The volume `b_c` of an app `a` is called like the volume `c` of an app `a_b`."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        if action == "cutover":
            await _act(importer, team, run_id, "stage")
        fake.volumes.add(volume)
        fake.made_by[volume] = "mtio_mtio"
        before = len(fake.calls)
        await _act(importer, team, run_id, action)
        run = await _run(run_id)
        await close_db()
        return run, fake.calls[before:]

    run, calls = asyncio.run(main())
    assert run.state == IMPORT_FAILED and "is taken" in run.error, run.log
    assert not any(volume in " ".join(call) for call in calls), calls
    assert ["compose", "-p", UUID, "stop"] not in calls and UUID in fake.running


@pytest.mark.parametrize("ended", [True, False])
def test_a_volume_isnt_the_imports_because_it_once_copied_to_that_name(actions_on, ended):
    """The app was removed with its data, or the import went back and somebody cleared what it left."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        for action in ("stage", "cutover", *(() if ended else ("rollback",))):
            await _act(importer, team, run_id, action)
        if ended:
            await _app_removed(team, "mtio")
        _off_the_server(fake)
        fake.running.add(UUID)
        fake.volumes.add("mtio_mtio-postgres-data")
        with pytest.raises(ImporterError) as refused:
            await _plan(importer, team)
        await close_db()
        return refused.value

    assert asyncio.run(main()).message == TAKEN


def test_an_import_goes_again_over_what_it_left(actions_on):
    """What it left is marked with the run that wrote it last: a later one that comes to its end takes
    the names out of the hands of those before it."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        old = await _plan(importer, team)
        for action in ("stage", "cutover", "rollback", "stage", "cutover", "rollback"):
            await _act(importer, team, old, action)
        assert (await _run(old)).state == IMPORT_ROLLED_BACK, (await _run(old)).log
        assert fake.marks["mtio"] == fake.marks["mtio_mtio-postgres-data"] == old
        later = await _plan(importer, team)
        for action in ("stage", "cutover"):
            await _act(importer, team, later, action)
        assert (await _run(later)).state == IMPORT_LIVE, (await _run(later)).log
        assert fake.marks["mtio"] == fake.marks["mtio_mtio-postgres-data"] == later
        # Removed, and its data stayed there without the panel's knowing.
        await _app_removed(team, "mtio")
        fake.running.add(UUID)
        with pytest.raises(ImporterError) as refused:
            await _plan(importer, team)
        await close_db()
        return refused.value

    assert asyncio.run(main()).message == TAKEN


def test_a_trial_copy_that_came_to_the_name_later_is_left_alone(actions_on):
    """The import had a trial copy, which went at its switch."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        for action in ("stage", "cutover", "rollback"):
            await _act(importer, team, run_id, action)
        fake.running.add("mtio-staging")
        fake.containers.add("mtio-staging")
        before = len(fake.calls)
        await _act(importer, team, run_id, "stage")
        run = await _run(run_id)
        await close_db()
        return run, fake.calls[before:]

    run, calls = asyncio.run(main())
    assert (run.state, run.error) == (IMPORT_FAILED, TAKEN), run.log
    assert "mtio-staging" in fake.running and not any("mtio-staging" in call for call in calls), calls


def test_a_volume_that_comes_during_the_switch_is_not_written_over(actions_on):
    """Coolify's containers can take minutes to stop."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        await _act(importer, team, run_id, "stage")

        async def comes(port: int) -> str:
            if UUID not in fake.running and "mtio" not in fake.running:
                fake.volumes.add("mtio_mtio-postgres-data")
            return await fake.probe(port)

        importer.probe = comes
        await _act(importer, team, run_id, "cutover")
        run = await _run(run_id)
        await close_db()
        return run

    run = asyncio.run(main())
    assert run.state == IMPORT_FAILED and TAKEN in run.error, run.log
    assert not any("mtio_mtio-postgres-data:/to" in call for call in fake.calls)
    assert "mtio_mtio-postgres-data" in fake.volumes and UUID in fake.running


@pytest.mark.parametrize("stack, mark, goes", [
    (None, "", True), ("", "run-1", True), ("", "run-0", True),
    ("", "", False), ("", "run-9", False), ("mtio_mtio", "", False), ("mtio_mtio", "run-1", False),
])
def test_a_copy_goes_only_into_a_volume_of_the_import(stack, mark, goes):
    """Docker answers the same when it made the volume and when there was one."""
    fake = FakeHost()
    if stack is not None:
        fake.volumes.add("shop_data")
        fake.made_by["shop_data"], fake.marks["shop_data"] = stack, mark
    host = HostOps(DockerEngine(runner=fake), helper_image="test")

    async def copy() -> str:
        try:
            await host.copy_volume(f"{UUID}_mtio-postgres-data", "shop_data", run_id="run-1", earlier={"run-0"})
        except DockerEngineError as exc:
            return exc.message
        return ""

    assert ("isn't this import's" not in asyncio.run(copy())) is goes
    assert any("shop_data:/to" in call for call in fake.calls) is goes
    assert fake.marks["shop_data"] == ("run-1" if goes else mark)


def test_an_import_from_before_the_marks_goes_back(actions_on):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        for action in ("stage", "cutover"):
            await _act(importer, team, run_id, action)
        fake.marks.clear()
        await _act(importer, team, run_id, "rollback")
        run = await _run(run_id)
        await close_db()
        return run

    run = asyncio.run(main())
    assert run.state == IMPORT_ROLLED_BACK, run.log
    assert "mtio" not in fake.running and UUID in fake.running


def test_coolify_serves_again_also_when_docker_doesnt_say_whats_there(actions_on):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        await _act(importer, team, run_id, "stage")

        async def breaks(port: int) -> str:
            if UUID not in fake.running:
                fake.silent = True
            return await fake.probe(port)

        importer.probe = breaks
        await _act(importer, team, run_id, "cutover")
        run = await _run(run_id)
        await close_db()
        return run

    run = asyncio.run(main())
    assert run.state == IMPORT_FAILED and "rolled back to Coolify" in run.error, run.log
    assert UUID in fake.running


def test_a_switch_that_failed_is_stopped_also_after_a_removal_under_its_name(actions_on):
    """An app of that name never ran, and was removed from the panel. What the import started is still
    there, and holds the ports."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        await _act(importer, team, run_id, "stage")
        importer.probe = _wrong(fake)
        await _act(importer, team, run_id, "cutover")
        assert (await _run(run_id)).state == IMPORT_FAILED
        fake.running.add("mtio")
        await _app_removed(team, "mtio")
        importer.probe = fake.probe
        await _act(importer, team, run_id, "rollback")
        run = await _run(run_id)
        await close_db()
        return run

    run = asyncio.run(main())
    assert run.state == IMPORT_ROLLED_BACK, run.log
    assert "mtio" not in fake.running and UUID in fake.running


@pytest.mark.parametrize("with_what", ["a new plan", "the old run"])
@pytest.mark.parametrize("there", ["volume", "stack"])
def test_an_import_that_went_back_knows_nothing_of_the_names_once_the_app_was_removed(
    actions_on, there, with_what
):
    """It had made both, and so did the later import that brought the app. Then the app was removed, and
    somebody else has one of its names."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        old = await _plan(importer, team)
        for action in ("stage", "cutover", "rollback"):
            await _act(importer, team, old, action)
        later = await _plan(importer, team)
        for action in ("stage", "cutover"):
            await _act(importer, team, later, action)
        assert (await _run(later)).state == IMPORT_LIVE
        await _app_removed(team, "mtio")
        _off_the_server(fake)
        fake.running.add(UUID)
        if there == "volume":
            fake.volumes.add("mtio_mtio-postgres-data")
        else:
            fake.running.add("mtio")
            fake.containers.add("mtio")
        fake.calls.clear()
        try:
            if with_what == "a new plan":
                await _plan(importer, team)
            else:
                await _act(importer, team, old, "stage")
                return (await _run(old)).error
        except ImporterError as exc:
            return exc.message
        finally:
            await close_db()

    assert asyncio.run(main()) == TAKEN
    assert not any("mtio_mtio-postgres-data:/to" in argv for argv in fake.calls)
    assert there == "volume" or "mtio" in fake.running


def test_a_trial_goes_on_when_an_app_that_never_ran_is_removed_from_its_name(actions_on):
    """That says nothing of the trial copy, which has a name of its own."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        await _act(importer, team, run_id, "stage")
        await _app_removed(team, "mtio")
        await _act(importer, team, run_id, "cutover")
        run = await _run(run_id)
        await close_db()
        return run

    run = asyncio.run(main())
    assert run.state == IMPORT_LIVE, run.log


def test_a_volume_another_import_made_meanwhile_is_not_written_over(actions_on):
    """Compose didn't make it, so it has no label of a stack."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        await _act(importer, team, run_id, "stage")
        fake.volumes.add("mtio_mtio-postgres-data")
        before = len(fake.calls)
        await _act(importer, team, run_id, "cutover")
        run = await _run(run_id)
        await close_db()
        return run, fake.calls[before:]

    run, calls = asyncio.run(main())
    assert run.state == IMPORT_FAILED and run.error == TAKEN, run.log
    assert not any("mtio_mtio-postgres-data" in " ".join(call) for call in calls), calls
    assert UUID in fake.running


def test_one_import_of_an_app_at_a_time(actions_on):
    """Two copies would write into the same volumes, and one that fails would start Coolify's
    containers beside the live app."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        first, second = await _plan(importer, team), await _plan(importer, team)
        await _act(importer, team, first, "stage")
        await _act(importer, team, second, "stage")
        assert (await _run(second)).state == IMPORT_STAGED, "only the trial was made again"
        await _act(importer, team, first, "cutover")
        assert (await _run(first)).state == IMPORT_LIVE
        # The trial copy of both is gone, so the second one holds its name no longer.
        left = await _run(second)
        assert left.state == IMPORT_PLANNED and "trial copy" in left.log.splitlines()[-1]
        assert await _why_not(await _tenant_id(), "mtio-staging") == ""
        said = []
        for state, action in ((IMPORT_STAGED, "stage"), (IMPORT_STAGED, "cutover"), (IMPORT_FAILED, "rollback")):
            await _set(second, state=state)
            with pytest.raises(ImporterError) as refused:
                await _act(importer, team, second, action)
            said.append((refused.value.status_code, refused.value.message))
        await close_db()
        return first, said

    first, said = asyncio.run(main())
    assert said == [(409, f"Import run {first} for this app is live.")] * 3
    assert "mtio" in fake.running and UUID not in fake.running


# ── Only what is still its own ───────────────────────────────────────────


@pytest.mark.parametrize("whose", ["another team's", "the same team's"])
@pytest.mark.parametrize("how", ["asked", "after a restart"])
def test_a_rollback_leaves_another_app_alone(actions_on, whose, how):
    """The imported app was removed, and a new one has its name."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        for action in ("stage", "cutover"):
            await _act(importer, team, run_id, action)
        await _app_removed(team, "mtio")
        owner = team if whose == "the same team's" else await _tenant_id()
        await _new_app(owner, "mtio")
        await _set(run_id, state=IMPORT_LIVE)  # As one from before its app's removal ended it.
        before = len(fake.calls)
        if how == "asked":
            await _act(importer, team, run_id, "rollback")
        else:
            await _restarted(importer, run_id, IMPORT_ROLLING_BACK)
        run = await _run(run_id)
        async with session_scope() as session:
            left = await session.scalar(select(TenantResource).where(TenantResource.external_id == "mtio"))
            rows = await session.scalar(select(Deployment).where(
                Deployment.project == "mtio", Deployment.removed_at.is_(None),
            ))
        await close_db()
        return run, fake.calls[before:], left, rows

    run, calls, left, deployment = asyncio.run(main())
    assert run.state == IMPORT_ROLLED_BACK, run.log
    assert not any("mtio" in call for call in calls), calls
    assert "mtio" in fake.running and UUID in fake.running
    assert left is not None and deployment.builder == "nixpacks"
    assert "isn't this import's" in run.log


def test_a_rollback_stops_what_an_earlier_run_left_on_the_ports(actions_on, monkeypatch):
    """The first run couldn't stop its own app again, and the second one never came that far."""
    fake = FakeHost()
    importer = _importer(fake)
    stop = DockerEngine.stop_stack

    async def busy(self, project):
        if project == "mtio":
            raise DockerEngineError(message="the server is busy", code=502)
        return await stop(self, project)

    async def main():
        team = await _tenant_id()
        first, second = await _plan(importer, team), await _plan(importer, team)
        await _act(importer, team, first, "stage")
        await _act(importer, team, second, "stage")
        monkeypatch.setattr(DockerEngine, "stop_stack", busy)
        importer.probe = _wrong(fake)
        await _act(importer, team, first, "cutover")
        said = (await _run(first)).log
        monkeypatch.setattr(DockerEngine, "stop_stack", stop)
        importer.probe = fake.probe
        assert "mtio" in fake.running
        await _set(second, state=IMPORT_FAILED)
        await _act(importer, team, second, "rollback")
        run = await _run(second)
        await close_db()
        return said, run

    said, run = asyncio.run(main())
    assert "mtio couldn't be stopped: the server is busy" in said
    assert run.state == IMPORT_ROLLED_BACK, run.log
    assert "mtio" not in fake.running and UUID in fake.running


def _wrong(fake: FakeHost):
    """The app comes up on the engine, and answers something else than it did."""
    async def probe(port: int) -> str:
        return "http:500" if "mtio" in fake.running else await fake.probe(port)

    return probe


def test_a_rollback_of_an_old_run_leaves_the_later_import_alone(actions_on):
    """The first one failed at its trial. The same app was imported again, and Coolify's containers are
    gone since."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        old = await _plan(importer, team)
        fake.fail_up = {"mtio-staging"}
        await _act(importer, team, old, "stage")
        assert (await _run(old)).state == IMPORT_FAILED
        fake.fail_up = set()
        run_id = await _plan(importer, team)
        for action in ("stage", "cutover", "finalize"):
            await _act(importer, team, run_id, action)
        assert (await _run(run_id)).state == IMPORT_FINALIZED
        fake.fail_start, before = True, len(fake.calls)
        await _act(importer, team, old, "rollback")
        # Also when Coolify's containers are there again.
        fake.fail_start = False
        await _act(importer, team, old, "rollback")
        async with session_scope() as session:
            rows = [
                await session.scalar(select(TenantResource.id).where(TenantResource.external_id == "mtio")),
                await session.scalar(select(Deployment.id).where(
                    Deployment.project == "mtio", Deployment.removed_at.is_(None),
                )),
            ]
        await close_db()
        return fake.calls[before:], rows

    calls, rows = asyncio.run(main())
    assert "mtio" in fake.running and all(rows)
    assert not any("mtio" in call for call in calls), calls


def test_the_trial_of_an_import_goes_without_what_isnt_its_own(actions_on):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        await _act(importer, team, run_id, "stage")
        await _new_app(await _tenant_id(), "mtio-staging")
        await _act(importer, team, run_id, "cutover")
        run = await _run(run_id)
        await close_db()
        return run

    run = asyncio.run(main())
    assert run.state == IMPORT_LIVE, run.log
    assert "mtio-staging" in fake.running and "mtio-staging_mtio-postgres-data" in fake.volumes
    assert not any(call[-3:] == ["rm", "-rf", "/dst/mtio-staging"] for call in fake.calls)


def test_a_rollback_that_failed_can_be_tried_again(actions_on):
    """The site is down then, and nothing else in the panel would bring it back."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        for action in ("stage", "cutover"):
            await _act(importer, team, run_id, action)
        fake.fail_start = True
        await _act(importer, team, run_id, "rollback")
        assert (await _run(run_id)).state == IMPORT_FAILED
        fake.fail_start = False
        await _act(importer, team, run_id, "rollback")
        run = await _run(run_id)
        await close_db()
        return run

    assert asyncio.run(main()).state == IMPORT_ROLLED_BACK
    assert UUID in fake.running and "mtio" not in fake.running


def test_an_import_ends_with_its_app(actions_on):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        for action in ("stage", "cutover"):
            await _act(importer, team, run_id, action)
        await _app_removed(team, "mtio")
        _off_the_server(fake)
        ended = await _run(run_id)
        for action in ("rollback", "finalize", "cutover"):
            with pytest.raises(ImporterError) as refused:
                await _act(importer, team, run_id, action)
            assert refused.value.status_code == 409
        again = await _run(await _plan(importer, team))
        await close_db()
        return ended, again

    ended, again = asyncio.run(main())
    assert ended.state == "ended" and "Coolify's containers are stopped" in ended.log
    assert again.state == IMPORT_PLANNED


@pytest.mark.parametrize("how", ["asked", "after a restart"])
def test_an_app_removed_while_its_import_is_finalized_ends_it(actions_on, how):
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        for action in ("stage", "cutover"):
            await _act(importer, team, run_id, action)

        async def gone(port: int) -> str:
            if "mtio" in fake.running:
                _off_the_server(fake)
                await _app_removed(team, "mtio")
            return "closed"

        importer.probe = gone
        if how == "asked":
            await _act(importer, team, run_id, "finalize")
        else:
            await _set(run_id, state=IMPORT_FINALIZING)
            await gone(0)
            await _restarted(importer, run_id, IMPORT_FINALIZING)
        run = await _run(run_id)
        await _plan(importer, team)  # And another import may follow.
        await close_db()
        return run

    run = asyncio.run(main())
    assert (run.state, run.error) == ("ended", ""), run.log
    assert not any(call[:4] == ["compose", "-p", UUID, "down"] for call in fake.calls)


def test_an_import_isnt_finalized_without_its_app(actions_on):
    """Something else may answer at its ports: Coolify's containers, started again by hand."""
    fake = FakeHost()
    importer = _importer(fake)

    async def main():
        team = await _tenant_id()
        run_id = await _plan(importer, team)
        for action in ("stage", "cutover"):
            await _act(importer, team, run_id, action)
        await _app_removed(team, "mtio")
        await _set(run_id, state=IMPORT_LIVE)  # As one from before its app's removal ended it.
        fake.running = {UUID}
        await _act(importer, team, run_id, "finalize")
        run = await _run(run_id)
        await close_db()
        return run

    assert asyncio.run(main()).state == "ended"
    assert UUID in fake.running
