"""restic, the program that keeps the backups: encrypted, and only what changed is stored.

It runs in a container, so nothing is installed on the server. It knows no teams or apps: whoever
calls it says which store, which folder and which tags. Passwords and keys go through the
environment, never through an argument, where every user of the server could read them.
"""

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from app.services.docker_engine import DockerEngine, Mount

logger = logging.getLogger("tetra.backups")

IMAGE = "restic/restic:0.20.0"
# Containers of this name are the panel's own backups and nothing else.
CONTAINER_PREFIX = "tetra-backup-"
CACHE = Mount("tetra-restic-cache", "/cache")
SOURCE = "/source"
TARGET = "/target"
_REPO = "/repo"
_FROM = "/from"

_NOT_THERE = 10
_LOCKED = 11
_REASONS = {
    3: "Some files couldn't be read.",
    _NOT_THERE: "The backups weren't found there.",
    _LOCKED: "Another backup is still using it.",
    12: "The key doesn't fit these backups.",
}


class ResticError(RuntimeError):
    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True, slots=True)
class Repo:
    """One store. ``folder`` is set when it is on this server."""

    location: str
    password: str = field(repr=False)
    folder: Path | None = None
    keys: dict[str, str] = field(default_factory=dict, repr=False)

    def mount(self, target: str, *, read_only: bool = False) -> list[Mount]:
        return [Mount(str(self.folder), target, read_only)] if self.folder else []


@dataclass(frozen=True, slots=True)
class Snapshot:
    id: str
    files: int
    bytes: int
    added: int


def here(folder: Path, password: str) -> Repo:
    return Repo(location=_REPO, password=password, folder=folder)


def away(endpoint: str, bucket: str, key_id: str, secret: str, team: str, password: str) -> Repo:
    """``team`` is the folder in the bucket. The panel's own backups have no team."""
    return Repo(
        location=f"s3:{endpoint.rstrip('/')}/{bucket}/{team or 'panel'}", password=password,
        keys={"AWS_ACCESS_KEY_ID": key_id, "AWS_SECRET_ACCESS_KEY": secret},
    )


class Restic:
    def __init__(self, engine: DockerEngine | None = None) -> None:
        self.engine = engine or DockerEngine()

    async def init(self, repo: Repo, *, like: Repo | None = None) -> None:
        """Make the store unless it is there. ``like`` lets copies from that one share pieces."""
        try:
            await self._run(repo, ["cat", "config"])
            return
        except ResticError as exc:
            if exc.code != _NOT_THERE:
                raise
        if like is None:
            await self._run(repo, ["init"])
            return
        await self._run(repo, ["init", "--copy-chunker-params"], source=like, source_read_only=True)

    async def backup(
        self, repo: Repo, source: Mount, tags: list[str], *, host: str = "tetra",
        inside: list[Mount] | None = None,
    ) -> Snapshot:
        """``host`` names what is backed up: restic compares a backup with the last of that name.
        ``inside`` are more folders, seen within ``source``."""
        every = [source, *(inside or [])]
        if not all(mount.read_only for mount in every):
            raise ValueError("What is backed up must be mounted read only.")
        marks = [part for tag in tags for part in ("--tag", tag)]
        out = await self._run(
            repo, ["backup", "--json", "--host", host, *marks, source.target], mounts=every
        )
        made = _summary(out)
        return Snapshot(
            id=str(made["snapshot_id"]), files=int(made.get("total_files_processed") or 0),
            bytes=int(made.get("total_bytes_processed") or 0), added=int(made.get("data_added") or 0),
        )

    async def copy(self, source: Repo, target: Repo, snapshot: str, tag: str) -> str:
        """Copy one backup. The copy gets an id of its own, so ``tag`` must be only on this one."""
        await self._run(target, ["copy", snapshot], source=source)
        found = await self.find(target, tag)
        if found is None:
            raise ResticError("The copy isn't there although no error was reported.")
        return found

    async def find(self, repo: Repo, tag: str) -> str | None:
        out = await self._run(repo, ["snapshots", "--json", "--tag", tag])
        try:
            listed = json.loads(out or "[]") or []
        except ValueError as exc:
            raise ResticError("restic's list of backups couldn't be read.") from exc
        return str(listed[-1]["id"]) if listed else None

    async def forget(self, repo: Repo, snapshots: list[str]) -> None:
        """Only those that are named. Without a name restic would take it as a rule for all."""
        if snapshots:
            await self._run(repo, ["forget", *snapshots])

    async def tidy(self, repo: Repo) -> None:
        """Free the space of what was forgotten."""
        await self._run(repo, ["prune"])

    async def restore(
        self, repo: Repo, snapshot: str, target: Mount, *, folder: str = SOURCE
    ) -> None:
        """Make ``target`` what ``folder`` was. Files made since then are removed."""
        await self._run(
            repo, ["restore", f"{snapshot}:{folder}", "--target", target.target, "--delete"],
            mounts=[target],
        )

    async def empty(self, target: Mount) -> None:
        await self._container(
            [target.target, "-mindepth", "1", "-delete"], [target], {}, network=False, entrypoint="find"
        )

    async def size(self, source: Mount) -> int:
        """How many bytes a volume or folder takes on the disk."""
        out = await self._container(
            ["-sk", source.target], [source], {}, network=False, entrypoint="du"
        )
        try:
            return int(out.split()[0]) * 1024
        except (IndexError, ValueError) as exc:
            raise ResticError("The size couldn't be measured.") from exc

    async def names_in(self, source: Mount) -> list[str]:
        """What is at the top of a volume."""
        out = await self._container(
            ["-A", source.target], [source], {}, network=False, entrypoint="ls"
        )
        return out.splitlines()

    async def _run(self, repo: Repo, args: list[str], *, source: Repo | None = None, **more) -> str:
        """Whoever calls has the only turn, so a lock was left behind by a run that was cut off.
        It is taken away, once."""
        try:
            return await self._ask(repo, args, source=source, **more)
        except ResticError as exc:
            if exc.code != _LOCKED:
                raise
        for locked in (repo, source):
            if locked is not None:
                await self._ask(locked, ["unlock", "--remove-all"])
        return await self._ask(repo, args, source=source, **more)

    async def _ask(
        self, repo: Repo, args: list[str], *, mounts: list[Mount] | None = None,
        source: Repo | None = None, source_read_only: bool = False,
    ) -> str:
        env = {
            "RESTIC_REPOSITORY": repo.location, "RESTIC_PASSWORD": repo.password,
            "RESTIC_CACHE_DIR": CACHE.target, **repo.keys,
        }
        every = [CACHE, *repo.mount(_REPO), *(mounts or [])]
        if source is not None:
            env |= {"RESTIC_FROM_REPOSITORY": _FROM, "RESTIC_FROM_PASSWORD": source.password}
            every += source.mount(_FROM, read_only=source_read_only)
        return await self._container(args, every, env, network=repo.folder is None)

    async def _container(
        self, args: list[str], mounts: list[Mount], env: dict[str, str], *,
        network: bool, entrypoint: str = "",
    ) -> str:
        code, out, err = await self.engine.run_once(
            IMAGE, args, name=f"{CONTAINER_PREFIX}{uuid4().hex[:12]}", mounts=mounts, env=env,
            network=network, entrypoint=entrypoint,
        )
        if code == 0:
            return out
        said = (err or out).strip()
        for name, value in env.items():
            if value and ("PASSWORD" in name or "SECRET" in name):
                said = said.replace(value, "…")
        logger.info("restic %s ended with %s: %s", args[0], code, said[-300:])
        raise ResticError(_REASONS.get(code) or said[-300:] or "restic failed.", code)


def _summary(out: str) -> dict:
    for line in reversed(out.splitlines()):
        try:
            said = json.loads(line)
        except ValueError:
            continue
        if isinstance(said, dict) and said.get("message_type") == "summary" and said.get("snapshot_id"):
            return said
    raise ResticError("restic didn't say what it backed up.")
