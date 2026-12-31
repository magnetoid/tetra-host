"""A pretend Docker and restic for the tests of backups, and a team with one app."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.db import close_db, init_db, session_scope
from app.models import Environment, Tenant, TenantResource, WorkspaceApp, WorkspaceProject
from app.models.backup import Backup, BackupStorage, BackupStore
from app.modules.backups import mail
from app.modules.backups.runner import DUMP, GB, BackupRunner
from app.services.docker_engine import DockerEngine
from app.services.restic import Snapshot
from app.services.secrets import encrypt

NIGHT = datetime(2026, 12, 24, 3, 0, tzinfo=UTC)
PG = "/var/lib/postgresql/data"
FILES_KEY, DB_KEY = "files:shop_uploads", "database:db"


def container(service, image, folder, volume):
    return {
        "Config": {"Image": image, "Env": [], "Labels": {"com.docker.compose.service": service}},
        "Mounts": [{"Type": "volume", "Name": volume, "Destination": folder}],
    }


WEB = container("web", "shop:1", "/uploads", "shop_uploads")
DATABASE = container("db", "postgres:16", PG, "shop_db")


class World:
    """What Docker and restic were asked, in order, and what they answer."""

    def __init__(self):
        self.now = NIGHT
        self.free = 500 * GB
        self.bytes = 1000
        self.containers = [WEB, DATABASE]
        self.said = []
        self.scripts = []
        self.broken = {}
        self.names = ["photo.jpg"]
        self.dumped = b"select 1;"
        self.count = 0
        # What each store has: by place, the id and tags of each backup.
        self.held = {"here": [], "away": []}
        # How often the database says that it isn't ready yet.
        self.asleep = 0
        self.engine = DockerEngine(runner=self._docker, pipe_runner=self._pipe)
        self.runner = self.new_runner()

    def new_runner(self):
        return BackupRunner(self.engine, self, now=lambda: self.now, free=lambda: self.free)

    def _say(self, what):
        self.said.append(what)
        for part, problem in self.broken.items():
            if part in what:
                if isinstance(problem, list):
                    if not problem:
                        continue
                    problem = problem.pop(0)
                    if problem is None:
                        continue
                raise problem

    async def _docker(self, argv, stdin, env):
        if "ps" in argv:
            return 0, json.dumps([{"ID": str(n)} for n, _ in enumerate(self.containers)]), ""
        if argv[1] == "inspect":
            return 0, json.dumps(self.containers), ""
        if "exec" in argv:  # Whether the database is ready.
            self.asleep -= 1
            return int(self.asleep >= 0), "", ""
        said = " ".join(argv[1:])
        self.said.append(said)
        if any(part in said and problem == "fail" for part, problem in self.broken.items()):
            return 1, "", "docker said no"
        return 0, "", ""

    async def _pipe(self, argv, source, target):
        what = "dump" if target else "load"
        self.said.append(what)
        self.scripts.append(argv[-1])
        if target:
            with open(target, "wb") as file:
                file.write(self.dumped)
        problem = self.broken.get(what)
        if isinstance(problem, list):
            problem = problem.pop(0) if problem else None
        if isinstance(problem, BaseException):
            raise problem
        return (1, "the database said no") if problem else (0, "")

    # restic, as app/services/restic.py has it
    async def init(self, repo, *, like=None):
        self._say(f"init {place(repo)}{' like here' if like else ''}")

    async def backup(self, repo, source, tags, *, host="tetra", inside=None, moving=False):
        assert source.read_only
        self._say(f"backup {place(repo)} {source.source.rsplit('/', 1)[-1]}")
        self.count += 1
        self.held[place(repo)].append((f"snap-{self.count}", tags))
        return Snapshot(id=f"snap-{self.count}", files=2, bytes=self.bytes, added=10)

    async def copy(self, source, target, snapshot, tag):
        self._say(f"copy {snapshot}")
        self.held["away"] += [(f"far-{snapshot}", tags) for i, tags in self.held["here"] if i == snapshot]
        return f"far-{snapshot}"

    async def forget(self, repo, snapshots):
        self._say(f"forget {place(repo)} {' '.join(sorted(snapshots))}")
        self.held[place(repo)] = [held for held in self.held[place(repo)] if held[0] not in snapshots]

    async def snapshots(self, repo):
        self._say_only(f"look {place(repo)}")
        return list(self.held[place(repo)])

    def _say_only(self, what):
        """Fails when it is to, and isn't written down."""
        for part, problem in self.broken.items():
            if part in what:
                raise problem

    async def tidy(self, repo):
        self._say(f"tidy {place(repo)}")

    async def unlock(self, repo):
        self._say(f"unlock {place(repo)}")

    async def restore(self, repo, snapshot, target, *, folder="/source"):
        self._say(f"restore {place(repo)} {snapshot}")
        if target.source.startswith("/"):
            (Path(target.source) / DUMP).write_bytes(self.dumped)

    async def empty(self, target):
        self._say(f"empty {target.source}")

    async def size(self, source, *, moving=False):
        return self.bytes

    async def names_in(self, source):
        return self.names


class MailWorld(World):
    """A server with a Mailcow. ``absent`` says how many messages each pass leaves out."""

    def __init__(self):
        self.mailcow = {"post": "/opt/post"}
        self.volumes = list(mail.VOLUMES.values())
        self.who = {"ana@shop.example": (206, 5000, 100_000), "bob@other.example": (0, 0, 0)}
        self.absent = []
        # Or: how many of five messages each pass has.
        self.holds = []
        self.mail_problem = ""
        self.searched = 0
        self.docker_api = "1.45"
        super().__init__()

    async def _docker(self, argv, stdin, env):
        told = " ".join(argv)
        if argv[1] == "ps" and f"service={mail.DOVECOT}" in told:
            self.searched += 1
            lines = [json.dumps({"stack": s, "folder": f}) for s, f in self.mailcow.items()]
            return 0, "\n".join(lines), ""
        if argv[1] == "version":
            return 0, f"{self.docker_api}\n", ""
        if argv[1:3] == ["volume", "ls"] and "project=post" in told:
            return 0, "\n".join(json.dumps({"volume": v, "name": f"post_{v}"}) for v in self.volumes), ""
        if "exec" in argv and argv[-4].endswith("-mailcow"):
            return await self.in_mailcow(argv[-4], argv[-1])
        return await super()._docker(argv, stdin, env)

    async def in_mailcow(self, service, script):
        if self.mail_problem:
            return 1, "", self.mail_problem
        if service == mail.MYSQL_SERVICE:
            rows = ("\t".join([address, *map(str, held)]) for address, held in self.who.items())
            return 0, "\n".join(rows), ""
        self.said.append(f"{service}: {script}")
        return 0, "", ""

    async def files_in(self, source):
        assert source.read_only and source.source == "post_vmail-vol-1"
        left_out = 4 if self.holds else self.absent.pop(0) if self.absent else 0
        return [f"{source.target}/shop.example/ana/Maildir/cur/{n}.x:2," for n in range(left_out + 1)]

    async def listed(self, repo, snapshot, folder):
        held = self.holds.pop(0) if self.holds else 1
        return [f"{folder}/shop.example/ana/Maildir/cur/{n}.x:2,S" for n in range(held)]


def place(repo):
    return "here" if repo.folder else "away"


def run(work):
    async def all_of_it():
        await init_db()
        try:
            return await work()
        finally:
            await close_db()

    return asyncio.run(all_of_it())


async def a_team(slug="acme", *, stack="shop", runs=True):
    """``runs``: its app went live, so the name on the server is the team's."""
    async with session_scope() as session:
        tenant = Tenant(name=slug, slug=slug)
        session.add(tenant)
        await session.flush()
        project = WorkspaceProject(tenant_id=tenant.id, slug="shop", name="Shop")
        session.add(project)
        await session.flush()
        environment = Environment(
            tenant_id=tenant.id, project_id=project.id, slug="production", name="Production"
        )
        session.add(environment)
        await session.flush()
        session.add(WorkspaceApp(
            tenant_id=tenant.id, environment_id=environment.id, name=stack, driver="engine",
            external_id=stack,
        ))
        if runs:
            session.add(TenantResource(
                tenant_id=tenant.id, provider="docker", resource_type="app", external_id=stack, display_name=stack,
            ))
        return tenant.id, environment.id


async def ready(*, storage=True):
    """As after setting up: the recovery key was confirmed."""
    async with session_scope() as session:
        there = {"endpoint": "https://s3.test", "bucket": "b", "key_id": "k", "secret": encrypt("s")}
        session.add(BackupStorage(
            id=1, recovery_confirmed_at=NIGHT, protected=storage, **(there if storage else {})
        ))
        session.add(BackupStore(tenant_id="", secret=encrypt("RECOVERY")))


async def all_backups(**only):
    async with session_scope() as session:
        rows = list(await session.scalars(
            select(Backup).filter_by(**only).order_by(Backup.created_at, Backup.item)
        ))
    return rows


async def one(**only):
    rows = await all_backups(**only)
    assert len(rows) == 1, rows
    return rows[0]


async def change(backup_id, **values):
    async with session_scope() as session:
        backup = await session.get(Backup, backup_id)
        for name, value in values.items():
            setattr(backup, name, value)


async def work_all(world):
    while await world.runner.work():
        pass
