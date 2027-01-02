"""Tetra Engine — talks to the Docker Engine directly (no Coolify in the data path).

Container/stack lifecycle is driven through the ``docker`` / ``docker compose`` CLIs over an
**injectable async command runner**, so the engine is fully unit-testable in-process without a
running Docker daemon (mirrors how ``tetra_cli`` injects an httpx transport). The real runner
shells out to ``docker``; tests inject a fake runner that records argv/stdin and returns canned
output.
"""

import asyncio
import gzip
import io
import json
import logging
import os
import re
import tarfile
from collections.abc import AsyncIterator, Awaitable, Callable, Collection
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import IO, Any

from app.config import get_settings
from app.services.child_env import child_env
from app.services.compose_guard import volume_names
from app.services.compute import percent_and_memory
from app.services.line_by_line import LineSink, run_line_by_line

logger = logging.getLogger(__name__)

# (argv, stdin, env) -> (returncode, stdout, stderr)
CommandRunner = Callable[[list[str], str | None, dict[str, str] | None], Awaitable[tuple[int, str, str]]]

# (argv, file to stream into stdin, file to write stdout into) -> (returncode, stderr). Files that
# end in .gz are packed.
PipeRunner = Callable[[list[str], str | None, str | None], Awaitable[tuple[int, str]]]

# (argv that writes, argv that reads what it writes, whether there is still room) -> how each ended
JoinedRunner = Callable[
    [list[str], list[str], Callable[[], bool]], Awaitable[tuple[int, str, int, str]]
]

# (argv, stdin, env, what to do with each line) -> (returncode, all it wrote)
LineRunner = Callable[
    [list[str], str | None, dict[str, str] | None, LineSink], Awaitable[tuple[int, str]]
]

_CHUNK = 1 << 16

_PROJECT_SANITIZE = re.compile(r"[^a-z0-9_-]+")
# The port in "{{upstreams 3000}}" and in "blog-app-1:3000".
_UPSTREAM_PORT = re.compile(r"[ :](\d+)(?:}}|$)")
_EDGE_LINE = (
    '{"name":{{json .Names}},"stack":{{json (.Label "com.docker.compose.project")}},'
    '"state":{{json .State}},"sites":{{json (.Label "tetra")}},'
    '"proxy":{{json (.Label "tetra.reverse_proxy")}},"log":{{json (.Label "tetra.log.format")}}}'
)
# What `docker compose run` starts beside a stack isn't a part of it.
_PART_LINE = (
    '{"stack":{{json (.Label "com.docker.compose.project")}},"name":{{json (.Label "com.docker.compose.service")}},'
    '"state":{{json .State}},"said":{{json .Status}},"once":{{json (.Label "com.docker.compose.oneoff")}}}'
)
_ENDED_WITH = re.compile(r"\((\d+)\)")
_LOOK = '{"status":{{json .State.Status}},"networks":{{json .NetworkSettings.Networks}},"log":{{json .HostConfig.LogConfig}}}'
_UNNAMED_VOLUME = re.compile(r"[0-9a-f]{64}")


@dataclass(slots=True)
class DockerEngineError(Exception):
    message: str
    code: int | None = None

    def __str__(self) -> str:
        return self.message


class DockerTooOld(DockerEngineError):
    pass


class NoRoom(DockerEngineError):
    """The server's disk got too full while something was copied."""


@dataclass(frozen=True, slots=True)
class StackContainer:
    id: str
    state: str  # Docker's word, as in ContainerState
    mounts: dict[str, str]  # folder -> the volume that is there


@dataclass(frozen=True, slots=True)
class StackPart:
    """One container of a stack, by the name of its service."""

    stack: str
    name: str
    state: str  # Docker's word, as in ContainerState
    # What it last ended with. None while it runs, and when Docker doesn't say.
    exit_code: int | None


@dataclass(frozen=True, slots=True)
class Standing:
    """How one container of a stack is doing right after it was started."""

    id: str
    name: str  # of its service
    state: str  # Docker's word, as in ContainerState
    exit_code: int
    # How often Docker has started it again since.
    restarts: int
    # starting | healthy | unhealthy, or empty when its image has no check of its own.
    health: str = ""


@dataclass(frozen=True, slots=True)
class ContainerState:
    """A one-container stack: Docker's word for how it is doing, and its private address."""

    status: str  # created | running | restarting | exited | dead | missing ...
    address: str


@dataclass(frozen=True, slots=True)
class SingleContainer:
    status: str
    networks: frozenset[str]
    # False when Docker keeps all it ever wrote, as it does unless told otherwise.
    log_ends: bool = True


@dataclass(frozen=True, slots=True)
class EdgeContainer:
    """A container that the router reads: which addresses it names, and where they lead."""

    name: str
    stack: str
    running: bool
    addresses: tuple[str, ...]
    port: str
    # As apps were deployed until 2026-12: other apps reach it there past the router.
    on_shared_network: bool = False
    # Whether the router writes down what it serves there.
    logged: bool = False

    @classmethod
    def read(cls, line: dict[str, Any]) -> "EdgeContainer":
        sites = str(line.get("sites") or "").replace(",", " ").split()
        found = _UPSTREAM_PORT.search(str(line.get("proxy") or ""))
        return cls(
            name=str(line.get("name") or ""),
            stack=str(line.get("stack") or ""),
            running=line.get("state") == "running",
            addresses=tuple(site.split("://")[-1] for site in sites),
            port=found.group(1) if found else "80",
            on_shared_network="upstreams" in str(line.get("proxy") or ""),
            logged=bool(line.get("log")),
        )


def sanitize_project_name(name: str) -> str:
    """Compose project names must be lowercase [a-z0-9_-], starting alphanumeric."""
    slug = _PROJECT_SANITIZE.sub("-", (name or "").strip().lower()).strip("-_")
    return slug or "app"


# Listing stacks is how pages learn what runs. A Docker that doesn't answer in this time is
# treated as one that is down, so the pages still open and say "unknown".
LIST_STACKS_SECONDS = 5.0
# Docker looks twice at every container, a second apart.
STATS_SECONDS = 60.0
# How often the free disk is looked at during a copy.
ROOM_SECONDS = 1.0
# Before the name of a stack: the container that measures its volumes.
MEASURER = "tetra-size-"
# Before the name of a volume: the containers that look into it, clear it or fill it.
FILLER = "tetra-fill-"


async def _default_line_runner(
    argv: list[str], stdin: str | None, env: dict[str, str] | None, on_line: LineSink
) -> tuple[int, str]:
    return await run_line_by_line(argv, None, on_line, stdin=stdin, env=env)


async def _default_runner(
    argv: list[str], stdin: str | None, env: dict[str, str] | None
) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE if stdin is not None else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=child_env(env),
    )
    try:
        out_b, err_b = await proc.communicate(stdin.encode() if stdin is not None else None)
    except asyncio.CancelledError:
        # Given up on (a time limit): don't leave it running.
        if proc.returncode is None:
            proc.kill()
        raise
    return proc.returncode or 0, out_b.decode("utf-8", "replace"), err_b.decode("utf-8", "replace")


def _open(path: str, mode: str) -> IO[bytes]:
    return gzip.open(path, mode) if path.endswith(".gz") else open(path, mode)  # type: ignore[return-value]


async def _default_pipe_runner(
    argv: list[str], stdin_path: str | None, stdout_path: str | None
) -> tuple[int, str]:
    """Run ``argv`` streaming a file into stdin and/or stdout into a file, packed if it ends in .gz.

    Streams in chunks, so a dump or restore never has to fit in memory.
    """
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE if stdin_path else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE if stdout_path else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
        env=child_env(),
    )

    async def feed() -> None:
        assert proc.stdin is not None
        try:
            with _open(stdin_path, "rb") as src:  # type: ignore[arg-type]
                while chunk := src.read(_CHUNK):
                    proc.stdin.write(chunk)
                    await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the process exited early; its exit code and stderr say why
        finally:
            proc.stdin.close()

    async def drain_out() -> None:
        assert proc.stdout is not None
        with _open(stdout_path, "wb") as dst:  # type: ignore[arg-type]
            while chunk := await proc.stdout.read(_CHUNK):
                dst.write(chunk)

    async def read_err() -> bytes:
        assert proc.stderr is not None
        return await proc.stderr.read()

    tasks = [read_err()]
    if stdin_path:
        tasks.append(feed())
    if stdout_path:
        tasks.append(drain_out())
    try:
        results = await asyncio.gather(*tasks)
        await proc.wait()
    except asyncio.CancelledError:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise
    err = results[0] if isinstance(results[0], bytes) else b""
    return proc.returncode or 0, err.decode("utf-8", "replace")


async def _default_joined(
    source: list[str], target: list[str], enough_room: Callable[[], bool]
) -> tuple[int, str, int, str]:
    """Run two programs at once, the first writing into the second. Neither is left behind."""
    read_end, write_end = os.pipe()
    running: list[asyncio.subprocess.Process] = []
    try:
        try:
            for argv, stdin, stdout in (
                (source, asyncio.subprocess.DEVNULL, write_end), (target, read_end, asyncio.subprocess.DEVNULL)
            ):
                running.append(await asyncio.create_subprocess_exec(
                    *argv, stdin=stdin, stdout=stdout, stderr=asyncio.subprocess.PIPE, env=child_env(),
                ))
        finally:
            # Held open here, neither would learn that the other one has ended.
            os.close(read_end)
            os.close(write_end)
        both = asyncio.gather(*(process.communicate() for process in running))
        while not (await asyncio.wait({both}, timeout=ROOM_SECONDS))[0]:
            if not enough_room():
                both.cancel()
                raise NoRoom(message="There isn't enough room on the server's disk for these files.", code=507)
        (_, wrote), (_, read) = both.result()
    finally:
        for process in running:
            if process.returncode is None:
                process.kill()
                await asyncio.shield(process.wait())
    return (
        running[0].returncode or 0, wrote.decode("utf-8", "replace"),
        running[1].returncode or 0, read.decode("utf-8", "replace"),
    )


def _parse_json_objects(text: str) -> list[dict[str, Any]]:
    """Parse `docker compose` JSON output — either a JSON array or newline-delimited objects."""
    text = (text or "").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
        if isinstance(parsed, dict):
            return [parsed]
    except json.JSONDecodeError:
        pass
    objects: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            objects.append(obj)
    return objects


@dataclass(frozen=True, slots=True)
class Mount:
    """A folder of the server or a Docker volume, seen inside a container at ``target``. With
    ``folder`` only that subfolder of the volume is seen; it must be there (Docker 26 and later)."""

    source: str
    target: str
    read_only: bool = False
    folder: str = ""

    def as_option(self) -> str:
        if "," in self.source + self.target + self.folder:
            raise ValueError("A path with a comma can't be mounted.")
        kind = "bind" if self.source.startswith("/") else "volume"
        option = f"type={kind},source={self.source},target={self.target}"
        if self.folder:
            # Docker drops whatever follows a line end, without an error.
            plain = re.fullmatch(r"[A-Za-z0-9._/-]+", self.folder)
            if kind == "bind" or not plain or {"", ".", ".."} & set(self.folder.split("/")):
                raise ValueError("Only a folder within a volume can be mounted by itself.")
            option += f",volume-subpath={self.folder}"
        return f"{option},readonly" if self.read_only else option


@dataclass(frozen=True, slots=True)
class Use:
    """Processor in thousandths of one, and memory in bytes."""

    cpu: int
    memory: int


class DockerEngine:
    def __init__(
        self,
        *,
        runner: CommandRunner | None = None,
        pipe_runner: PipeRunner | None = None,
        joined: JoinedRunner | None = None,
        line_runner: LineRunner | None = None,
        docker_bin: str = "docker",
    ) -> None:
        self._run = runner or _default_runner
        self._pipe = pipe_runner or _default_pipe_runner
        self._joined = joined or _default_joined
        self._by_line = line_runner or _default_line_runner
        self.docker = docker_bin

    async def _docker(
        self, *args: str, stdin: str | None = None, env: dict[str, str] | None = None
    ) -> str:
        try:
            rc, out, err = await self._run([self.docker, *args], stdin, env)
        except OSError as exc:  # docker binary missing / not reachable
            logger.warning("docker binary unavailable: %s", exc)
            raise DockerEngineError(message=f"Docker is not available: {exc}", code=503) from exc
        if rc != 0:
            detail = err.strip() or out.strip() or f"docker {args[0] if args else ''} failed"
            # 502 (bad gateway): docker ran but failed. NOTE: the subprocess exit code is
            # NOT an HTTP status — keep it in the message, never in `code`.
            raise DockerEngineError(message=f"{detail[:500]} (docker exit {rc})", code=502)
        return out

    async def _docker_by_line(
        self, *args: str, stdin: str, env: dict[str, str] | None, on_line: LineSink
    ) -> None:
        """Like ``_docker``, and what it writes is heard while it works. When it fails, the end of that
        says why."""
        try:
            rc, said = await self._by_line([self.docker, *args], stdin, env, on_line)
        except OSError as exc:
            logger.warning("docker binary unavailable: %s", exc)
            raise DockerEngineError(message=f"Docker is not available: {exc}", code=503) from exc
        if rc != 0:
            last = next((line.strip() for line in reversed(said.splitlines()) if line.strip()), "docker failed")
            raise DockerEngineError(message=f"{last[:400]} (docker exit {rc})", code=502)

    async def is_available(self) -> bool:
        try:
            await self.version()
            return True
        except (DockerEngineError, FileNotFoundError, OSError):
            return False

    async def version(self) -> str:
        out = await self._docker("version", "--format", "{{.Server.Version}}")
        return out.strip()

    # ── Stack lifecycle (one compose project per installed app) ───────────

    async def pull_images(
        self, project: str, compose_yaml: str, env: dict[str, str] | None, on_line: LineSink
    ) -> None:
        """Downloads what the stack is made from and isn't on the server yet."""
        await self._docker_by_line(
            "compose", "-p", sanitize_project_name(project), "-f", "-", "--env-file", "/dev/null",
            "pull", "--policy", "missing",
            stdin=compose_yaml, env=env, on_line=on_line,
        )

    async def deploy_stack(
        self, project: str, compose_yaml: str, env: dict[str, str] | None = None,
        *, on_line: LineSink | None = None,
    ) -> dict[str, Any]:
        """`docker compose -p <project> -f - up -d` with the compose piped on stdin.

        ``env`` values are exposed to compose's ``${VAR}`` interpolation via the process env,
        which is how the rendered SERVICE_* secrets reach the template. Compose would also read
        the `.env` of the folder it is started in, which is the panel's own.
        """
        project = sanitize_project_name(project)
        logger.info("deploying compose stack %s", project)
        if "tetra.log" in compose_yaml and await self.router_log_never_ends():
            from app.services.edge import without_request_log

            logger.warning("requests to '%s' aren't written down: the router's log has no end", project)
            compose_yaml = without_request_log(compose_yaml)
        args = (
            "compose", "-p", project, "-f", "-", "--env-file", "/dev/null", "up", "-d", "--remove-orphans",
        )
        if on_line is None:
            await self._docker(*args, stdin=compose_yaml, env=env)
        else:
            await self._docker_by_line(*args, stdin=compose_yaml, env=env, on_line=on_line)
        return {"ok": True, "project": project}

    async def deploy_public_stack(
        self, project: str, compose_yaml: str, env: dict[str, str] | None = None,
        *, on_line: LineSink | None = None,
    ) -> dict[str, Any]:
        """One that visitors open: the router joins the app's own network. Before too, so that a
        new version of an app that runs has no moment without it."""
        await self.let_router_in(project)
        result = await self.deploy_stack(project, compose_yaml, env, on_line=on_line)
        if not await self.let_router_in(project):
            logger.warning("the router isn't on the network of '%s'", project)
        return result

    async def let_router_in(self, project: str) -> bool:
        """Whether the router is on the app's network now."""
        return await self._router("connect", project)

    async def let_router_in_everywhere(self) -> None:
        """A router that was set up anew is on no app's network."""
        settings = get_settings()
        if not (settings.edge_network and settings.apps_base_domain and settings.enable_provider_actions):
            return
        # The stack that holds an app's own domains has no network.
        stacks = {c.stack for c in await self.edge_containers() if c.stack and not c.stack.endswith("_domains")}
        for stack in sorted(stacks):
            await self.let_router_in(stack)

    async def _router(self, action: str, project: str) -> bool:
        settings = get_settings()
        if not (settings.edge_network and settings.apps_base_domain):
            return True
        network = f"{sanitize_project_name(project)}_default"
        force = ["--force"] if action == "disconnect" else []
        try:
            await self._docker("network", action, *force, network, settings.edge_container)
        except DockerEngineError as exc:
            if "already exists" in exc.message:
                return True
            logger.debug("router: %s %s: %s", action, network, exc)
            return False
        return True

    async def _docker_in_time(self, *args: str) -> str:
        """For a page that waits for the answer."""
        try:
            return await asyncio.wait_for(self._docker(*args), LIST_STACKS_SECONDS)
        except TimeoutError as exc:
            logger.warning("docker %s didn't answer within %ss", args[0], LIST_STACKS_SECONDS)
            raise DockerEngineError(message="Docker didn't answer in time.", code=504) from exc

    async def names_in_use(self) -> set[str]:
        """Every stack that has a container or a volume on this server, running or not, also those
        that the panel knows nothing of. One of which only an empty network is left doesn't count:
        nothing in the panel could remove that, and the name would be lost."""
        async def ask() -> set[str]:
            containers = await self._docker(
                "ps", "--all", "--format", '{{.Label "com.docker.compose.project"}}'
            )
            found = {line.strip() for line in containers.splitlines()}
            return (found | set((await self._all_volumes()).values())) - {""}

        try:
            return await asyncio.wait_for(ask(), LIST_STACKS_SECONDS)
        except TimeoutError as exc:
            logger.warning("docker didn't say within %ss which names are in use", LIST_STACKS_SECONDS)
            raise DockerEngineError(message="Docker didn't answer in time.", code=504) from exc

    async def left_under(self, stack: str) -> tuple[set[str], set[str]]:
        """What a stack's containers were made from, and its volumes: that says whose it is."""
        ids = (await self._docker(
            "ps", "--all", "--no-trunc", "--quiet", "--filter", f"label=com.docker.compose.project={stack}"
        )).split()
        images = await self._docker(
            "inspect", "--type", "container", "--format", "{{.Config.Image}}", *ids
        ) if ids else ""
        volumes = {name for name, owner in (await self._all_volumes()).items() if owner == stack}
        return {line.strip() for line in images.splitlines() if line.strip()}, volumes

    async def list_stacks(self) -> list[dict[str, Any]]:
        return _parse_json_objects(
            await self._docker_in_time("compose", "ls", "--all", "--format", "json")
        )

    async def stack_ps(self, project: str) -> list[dict[str, Any]]:
        project = sanitize_project_name(project)
        out = await self._docker("compose", "-p", project, "ps", "--all", "--format", "json")
        return _parse_json_objects(out)

    async def inspect_stack(self, project: str) -> list[dict[str, Any]]:
        """All that Docker knows of a stack's containers, stopped ones too. It holds the app's
        passwords and the server's folders: never hand it on as it is."""
        ids = [str(c.get("ID") or c.get("Id") or "") for c in await self.stack_ps(project)]
        ids = [cid for cid in ids if cid]
        return _parse_json_objects(await self._docker("inspect", *ids)) if ids else []

    async def how_it_stands(self, project: str) -> list[Standing]:
        """Every container of a stack, without what `docker compose run` starts beside it."""
        found = []
        for one in await self.inspect_stack(project):
            labels = (one.get("Config") or {}).get("Labels") or {}
            if str(labels.get("com.docker.compose.oneoff")).lower() == "true":
                continue
            state = one.get("State") or {}
            found.append(Standing(
                id=str(one.get("Id") or ""), name=str(labels.get("com.docker.compose.service") or ""),
                state=str(state.get("Status") or ""), exit_code=int(state.get("ExitCode") or 0),
                restarts=int(one.get("RestartCount") or 0),
                health=str((state.get("Health") or {}).get("Status") or "").replace("none", ""),
            ))
        return sorted(found, key=lambda one: one.name)

    async def last_lines(self, container: str, count: int = 20) -> list[str]:
        """What a container wrote last, errors too."""
        rc, out, err = await self._run([self.docker, "logs", "--tail", str(count), container], None, None)
        if rc != 0:
            raise DockerEngineError(message=f"{err.strip()[-500:]} (docker exit {rc})", code=502)
        return (out + err).splitlines()[-count:]

    async def container_state(self, project: str) -> ContainerState:
        ids = [str(c.get("ID") or c.get("Id") or "") for c in await self.stack_ps(project)]
        ids = [cid for cid in ids if cid]
        found = _parse_json_objects(await self._docker("inspect", ids[0])) if ids else []
        if not found:
            return ContainerState("missing", "")
        networks = (found[0].get("NetworkSettings") or {}).get("Networks") or {}
        addresses = [str(n.get("IPAddress") or "") for n in networks.values()]
        return ContainerState(
            status=str((found[0].get("State") or {}).get("Status") or ""),
            address=next((a for a in addresses if a), ""),
        )

    async def router_log_never_ends(self) -> bool:
        """Whether writing down requests would fill the disk. ``scripts/install-edge.sh --renew``
        gives such a router a log with an end."""
        router = await self.look_at(get_settings().edge_container)
        return router is not None and not router.log_ends

    async def edge_containers(self) -> list[EdgeContainer]:
        """Every container that the router reads a route from, whoever it belongs to. Stopped
        ones too: they count again as soon as somebody starts them."""
        out = await self._docker("ps", "--all", "--filter", "label=tetra", "--format", _EDGE_LINE)
        return [EdgeContainer.read(line) for line in _parse_json_objects(out)]

    async def parts_of_stacks(self) -> dict[str, list[StackPart]]:
        """The containers of every stack on the server, with one question."""
        out = await self._docker_in_time(
            "ps", "--all", "--filter", "label=com.docker.compose.project", "--format", _PART_LINE
        )
        found: dict[str, list[StackPart]] = {}
        for line in _parse_json_objects(out):
            if str(line.get("once")).lower() == "true":
                continue
            state = str(line.get("state") or "")
            ended = None if state == "running" else _ENDED_WITH.search(str(line.get("said") or ""))
            part = StackPart(
                str(line.get("stack") or ""), str(line.get("name") or ""), state,
                int(ended.group(1)) if ended else None,
            )
            found.setdefault(part.stack, []).append(part)
        return found

    async def public_container(self, project: str) -> tuple[str, str] | None:
        """Name and port of the app's container that answers visitors."""
        own = [c for c in await self.edge_containers() if c.stack == project]
        found = next((c for c in own if c.running), own[0] if own else None)
        return (found.name, found.port) if found else None

    async def look_at(self, container: str) -> "SingleContainer | None":
        """A container that isn't part of an app. ``None`` when there is none of that name."""
        try:
            out = await self._docker("inspect", "--type", "container", "--format", _LOOK, container)
        except DockerEngineError as exc:
            if "no such" in exc.message.lower():
                return None
            raise
        found = _parse_json_objects(out)
        if not found:
            return None
        log = found[0].get("log") or {}
        return SingleContainer(
            status=str(found[0].get("status") or ""),
            networks=frozenset(found[0].get("networks") or {}),
            log_ends=log.get("Type") != "json-file" or "max-size" in (log.get("Config") or {}),
        )

    async def start_stack(self, project: str, services: list[str] | None = None) -> dict[str, Any]:
        """All of it, or only these services."""
        project = sanitize_project_name(project)
        logger.info("starting compose stack %s", project)
        await self._docker("compose", "-p", project, "start", *(services or []))
        return {"ok": True, "project": project}

    async def stop_stack(self, project: str) -> dict[str, Any]:
        project = sanitize_project_name(project)
        logger.info("stopping compose stack %s", project)
        await self._docker("compose", "-p", project, "stop")
        return {"ok": True, "project": project}

    async def pause_stack(self, project: str) -> None:
        """Its programs stand still, so nothing they write is half done."""
        await self._docker("compose", "-p", sanitize_project_name(project), "pause")

    async def gateways_of(self, container: str) -> set[str]:
        """The addresses from which whatever runs on the server itself reaches a container. No
        other container can have one."""
        out = await self._docker(
            "inspect", "--type", "container", "--format",
            "{{range .NetworkSettings.Networks}}{{.Gateway}} {{.IPv6Gateway}} {{end}}", container,
        )
        return set(out.split())

    async def unpause_stack(self, project: str) -> None:
        await self._docker("compose", "-p", sanitize_project_name(project), "unpause")

    async def stop_services(self, project: str, services: list[str]) -> None:
        if services:
            await self._docker("compose", "-p", sanitize_project_name(project), "stop", *services)

    async def restart_stack(self, project: str) -> dict[str, Any]:
        project = sanitize_project_name(project)
        logger.info("restarting compose stack %s", project)
        await self._docker("compose", "-p", project, "restart")
        return {"ok": True, "project": project}

    async def keep_up(self, stacks: dict[str, set[str]]) -> list[str]:
        """Give the running containers of these services (by stack) a restart rule if they have none.
        Docker changes it in place: nothing stops. Returns the names of those it changed."""
        out = await self._docker("ps", "--quiet", "--filter", "label=com.docker.compose.project")
        ids = out.split()
        if not ids:
            return []
        without: dict[str, str] = {}
        for container in _parse_json_objects(await self._docker("inspect", *ids)):
            labels = (container.get("Config") or {}).get("Labels") or {}
            rule = ((container.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name")
            services = stacks.get(labels.get("com.docker.compose.project"), set())
            if labels.get("com.docker.compose.service") in services and rule in ("", "no", None):
                without[container["Id"]] = str(container.get("Name") or "").lstrip("/")
        if without:
            await self._docker("update", "--restart", "unless-stopped", *without)
        return sorted(without.values())

    async def stack_mounts(self, project: str) -> list[dict[str, Any]]:
        """Volumes and bind mounts of a stack's containers, one entry per mount.

        Host paths are left out on purpose: tenants see the volume name and where it is
        mounted inside the container, never the layout of the shared host.
        """
        containers = await self.stack_ps(project)
        ids = [str(c.get("ID") or c.get("Id") or "") for c in containers]
        ids = [cid for cid in ids if cid]
        if not ids:
            return []
        out = await self._docker("inspect", *ids)
        mounts: list[dict[str, Any]] = []
        for container in _parse_json_objects(out):
            labels = (container.get("Config") or {}).get("Labels") or {}
            service = str(labels.get("com.docker.compose.service") or "")
            for mount in container.get("Mounts") or []:
                kind = str(mount.get("Type") or "")
                mounts.append(
                    {
                        "service": service,
                        "type": kind,
                        "name": str(mount.get("Name") or "") if kind == "volume" else "",
                        "destination": str(mount.get("Destination") or ""),
                        "read_only": not bool(mount.get("RW", True)),
                    }
                )
        mounts.sort(key=lambda m: (m["service"], m["destination"]))
        return mounts

    # ── Volumes ──────────────────────────────────────────────────────────

    async def _all_volumes(self) -> dict[str, str]:
        """Each volume on the server and the stack whose Compose made it, "" for none."""
        out = await self._docker(
            "volume", "ls", "--format", '{{.Name}}\t{{.Label "com.docker.compose.project"}}'
        )
        rows = (line.partition("\t") for line in out.splitlines() if line.strip())
        return {name.strip(): stack.strip() for name, _, stack in rows}

    async def volumes_of(self, project: str) -> dict[str, str]:
        """What Compose calls each volume of a stack, and Docker's name of it."""
        out = await self._docker(
            "volume", "ls", "--filter", f"label=com.docker.compose.project={project}", "--format",
            '{"volume":{{json (.Label "com.docker.compose.volume")}},"name":{{json .Name}}}',
        )
        return {v["volume"]: v["name"] for v in _parse_json_objects(out) if v.get("volume")}

    async def stacks_with(self, service: str) -> dict[str, str]:
        """Every stack that has a service of this name, stopped ones too, and the folder it was
        started from ("" when Docker doesn't know)."""
        out = await self._docker(
            "ps", "--all", "--filter", f"label=com.docker.compose.service={service}", "--format",
            '{"stack":{{json (.Label "com.docker.compose.project")}},'
            '"folder":{{json (.Label "com.docker.compose.project.working_dir")}}}',
        )
        return {s["stack"]: s.get("folder") or "" for s in _parse_json_objects(out) if s.get("stack")}

    async def mounted_volumes(self) -> dict[str, list[str]]:
        """The volumes that each stack's containers use, asked for once for the whole server.
        Folders of the server are left out."""
        try:
            out = await asyncio.wait_for(
                self._docker(
                    "ps", "--all", "--no-trunc", "--format",
                    '{{.Label "com.docker.compose.project"}}\t{{.Mounts}}',
                ),
                LIST_STACKS_SECONDS,
            )
        except TimeoutError as exc:
            raise DockerEngineError(message="Docker didn't answer in time.", code=504) from exc
        found: dict[str, dict[str, None]] = {}
        for line in out.splitlines():
            stack, _, mounts = line.partition("\t")
            names = [m for m in map(str.strip, mounts.split(",")) if m and "/" not in m]
            if stack.strip() and names:
                found.setdefault(stack.strip(), {}).update(dict.fromkeys(names))
        return {stack: list(names) for stack, names in found.items()}

    async def volumes_by_stack(self) -> dict[str, list[str]]:
        """What ``stack_volumes`` answers, for every stack of the server at once."""
        made, mounted = await self._all_volumes(), await self.mounted_volumes()
        found: dict[str, list[str]] = {}
        for name, stack in sorted(made.items()):
            stack = stack or next((s for s in sorted(mounted) if name in mounted[s]), "")
            if stack:
                found.setdefault(stack, []).append(name)
        return found

    async def size_of_volumes(self, volumes: list[str], *, name: str, image: str) -> int:
        """How many bytes the volumes take together, read by a container called ``name`` that can't
        change them. They must be there: Docker would make one that isn't."""
        mounts = [Mount(volume, f"/v/{n}", read_only=True) for n, volume in enumerate(volumes)]
        _, out, err = await self.run_once(
            image, ["nice", "-n", "19", "du", "-sk", *(m.target for m in mounts)],
            name=name, mounts=mounts, env={}, network=False,
        )
        # A file that goes away meanwhile is an error too, but the sizes are there.
        sizes = [line.split("\t")[0] for line in out.splitlines() if "\t/v/" in line]
        if len(sizes) != len(volumes):
            raise DockerEngineError(message=err.strip()[-500:] or "du gave no size", code=502)
        return sum(map(int, sizes)) * 1024

    async def stack_volumes(self, project: str) -> list[str]:
        """Those that Compose made for the stack, and those its containers use without another
        stack having made them: the importer makes its own, and an image may declare some."""
        project = sanitize_project_name(project)
        used = {mount["name"] for mount in await self.stack_mounts(project)}
        return sorted(
            name for name, stack in (await self._all_volumes()).items()
            if stack == project or (not stack and name in used)
        )

    async def leftover_volumes(self, project: str, compose_yaml: str) -> list[str]:
        """What a stack that is new under this name would find and take for its own. Compose gives
        it a volume of the right name whoever made it, and "blog" with a volume "x_db" makes the
        same name as "blog_x" with "db"."""
        project = sanitize_project_name(project)
        wanted = volume_names(project, compose_yaml)
        return sorted(
            name for name, stack in (await self._all_volumes()).items()
            if stack == project or name in wanted
        )

    async def existing_volumes(self, names: list[str]) -> list[str]:
        if not names:
            return []
        there = await self._all_volumes()
        return sorted(name for name in names if name in there)

    async def remove_volumes(self, names: list[str]) -> list[str]:
        """Gives back those that are still there."""
        if not names:
            return []
        for name in names:
            try:
                await self._docker("volume", "rm", name)
            except DockerEngineError as exc:  # Already gone with the stack, or in use.
                logger.info("volume %s was not removed: %s", name, exc)
        return await self.existing_volumes(names)

    # ── Filling a volume before a version starts ─────────────────────────

    async def newest_container(self, stack: str) -> StackContainer | None:
        """The app's container, whatever it is doing."""
        newest = await self._newest(stack)
        if newest is None:
            return None
        return StackContainer(
            id=str(newest.get("Id") or ""), state=str(newest["State"].get("Status") or ""),
            mounts={
                str(m.get("Destination") or ""): str(m.get("Name") or "")
                for m in newest.get("Mounts") or [] if m.get("Type") == "volume" and m.get("Name")
            },
        )

    async def started_with(self, stack: str) -> tuple[str, dict[str, str]] | None:
        """The image of the app's container, and the variables it was given, without those that the
        image has itself. They hold passwords: never log them."""
        newest = await self._newest(stack)
        if newest is None:
            return None
        config = newest.get("Config") or {}
        image = str(config.get("Image") or "")
        # By its own id: the name may mean another image by now.
        of_the_image = (await self._config_of(str(newest.get("Image") or image))).get("Env") or []
        given = [one for one in config.get("Env") or [] if "=" in one and one not in of_the_image]
        return image, dict(one.split("=", 1) for one in given)

    async def _newest(self, stack: str) -> dict[str, Any] | None:
        """Of several containers the one that was started last. One that never started holds nothing
        of the app."""
        never = "0001-01-01"
        found = [
            c for c in await self.inspect_stack(stack)
            if not str((c.get("State") or {}).get("StartedAt") or never).startswith(never)
        ]
        return max(found, key=lambda c: str(c["State"]["StartedAt"]), default=None)

    async def make_volume(self, stack: str, name: str) -> str:
        """As Compose would make it, or the one that is there already. Two stacks can come to the
        same name, so whose it is counts: what follows may clear it."""
        volume = f"{stack}_{name}"
        await self._docker(
            "volume", "create", "--label", f"com.docker.compose.project={stack}",
            "--label", f"com.docker.compose.volume={name}", volume,
        )
        owner = await self._docker(
            "volume", "inspect", "--format", '{{index .Labels "com.docker.compose.project"}}', volume
        )
        if owner.strip() != stack:
            raise DockerEngineError(
                message=f"The name of the volume '{name}' is taken on this server. Choose another name.",
                code=409,
            )
        return volume

    async def unnamed_volume(self) -> str:
        return (await self._docker("volume", "create")).strip()

    async def data_root(self) -> str:
        """The folder on the server that holds the volumes."""
        return (await self._docker("info", "--format", "{{.DockerRootDir}}")).strip()

    async def owners_of(self, volumes: list[str]) -> dict[str, str]:
        """The stack of each volume that is there, "" for one that Compose didn't make."""
        if not volumes:
            return {}
        there = await self._all_volumes()
        return {name: there[name] for name in volumes if name in there}

    async def _in_volume(self, volume: str, *command: str, read_only: bool = False) -> str:
        code, out, err = await self.run_once(
            get_settings().import_helper_image, list(command), name=f"{FILLER}{volume}",
            mounts=[Mount(volume, "/v", read_only=read_only)], env={}, network=False,
        )
        if code != 0:
            raise DockerEngineError(message=err.strip()[-500:] or f"{command[0]} failed", code=502)
        return out

    async def is_empty(self, volume: str) -> bool:
        return not (await self._in_volume(volume, "ls", "-A", "/v", read_only=True)).strip()

    async def clear(self, volume: str) -> None:
        await self._in_volume(volume, "find", "/v", "-mindepth", "1", "-delete")

    async def give_to(self, volume: str, owner: tuple[int, int]) -> None:
        """Its top folder, so that a program that isn't root can write into it."""
        await self._in_volume(volume, "chown", f"{owner[0]}:{owner[1]}", "/v")

    @asynccontextmanager
    async def _made_only(self, image: str, *options: str) -> AsyncIterator[str]:
        """A container that is never started, only copied from or into."""
        # An image may name no program, and Docker wants one.
        made = (await self._docker("create", "--network", "none", *options, image, "true")).strip()
        try:
            yield made
        finally:
            try:
                await asyncio.shield(self._docker("rm", "--force", "--volumes", made))
            except DockerEngineError as exc:
                logger.warning("a helper container stayed behind: %s", exc)

    async def _config_of(self, image: str) -> dict[str, Any]:
        found = _parse_json_objects(
            await self._docker("image", "inspect", "--format", "{{json .Config}}", image)
        )
        return found[0] if found else {}

    async def labels_of(self, image: str) -> dict[str, str]:
        return (await self._config_of(image)).get("Labels") or {}

    async def declared_folders(self, image: str) -> set[str]:
        """Those its Dockerfile names with VOLUME."""
        return {folder.rstrip("/") or "/" for folder in (await self._config_of(image)).get("Volumes") or {}}

    async def image_user(self, image: str) -> tuple[int, int] | None:
        """The user and group the image's program runs as, ``None`` when it can't be told. Nothing
        of the image runs for it."""
        user, _, group = str((await self._config_of(image)).get("User") or "").partition(":")
        if user in ("", "0", "root") and not group:
            return 0, 0
        if user.isdigit() and group.isdigit():
            return int(user), int(group)
        async with self._made_only(image) as made:
            users = await self._lines_of(made, "/etc/passwd")
            groups = await self._lines_of(made, "/etc/group") if group else []
        known = next((u for u in users if len(u) > 3 and user in (u[2] if user.isdigit() else u[0],)), None)
        if known is None and not user.isdigit():
            return None
        try:
            uid = int(known[2]) if known else int(user)
            if not group:
                return uid, int(known[3]) if known else 0
            if group.isdigit():
                return uid, int(group)
            found = next((g for g in groups if len(g) > 2 and g[0] == group), None)
            return (uid, int(found[2])) if found else None
        except ValueError:
            return None

    async def _lines_of(self, container: str, path: str) -> list[list[str]]:
        """Of a list of users or groups, each line's fields. Empty when there is none."""
        try:
            packed = await self._docker("cp", f"{container}:{path}", "-")
            with tarfile.open(fileobj=io.BytesIO(packed.encode()), mode="r:") as tar:
                members = [tar.extractfile(m) for m in tar.getmembers() if m.isfile()]
                text = "".join(m.read().decode("utf-8", "replace") for m in members if m)
        except (DockerEngineError, tarfile.TarError) as exc:
            logger.info("%s of an image not read: %s", path, exc)
            return []
        return [line.split(":") for line in text.splitlines()]

    async def bring_files(
        self, container: str, folder: str, volume: str, *, enough_room: Callable[[], bool]
    ) -> bool:
        """What is in a folder of a container, into a volume, with its owners. Docker packs and
        unpacks it, so neither the image nor the app needs a tool for it. ``False`` when there is no
        such folder. Docker lets nobody at the container until this has ended."""
        packed = f"{container}:{folder}/."
        helper = get_settings().import_helper_image
        mount = Mount(volume, "/v").as_option()
        async with self._made_only(helper, "--name", f"{FILLER}{volume}", "--mount", mount) as made:
            try:
                wrote, why, read, why_not = await self._joined(
                    [self.docker, "cp", packed, "-"], [self.docker, "cp", "-", f"{made}:/v"], enough_room,
                )
            except OSError as exc:
                raise DockerEngineError(message=f"Docker is not available: {exc}", code=503) from exc
        if wrote != 0 and "could not find the file" in why.lower():
            return False
        if wrote != 0 or read != 0:
            detail = (why if wrote else why_not).strip()[-500:]
            raise DockerEngineError(message=f"The files of {folder} couldn't be copied: {detail}", code=502)
        # The folder itself comes first, but Docker passes over it when it unpacks into one that is
        # there, and the volume's would stay root's.
        top = await self._first_packed(packed)
        await self._in_volume(
            volume, "sh", "-c", 'chown "$1" /v && chmod "$2" /v', "sh",
            f"{top.uid}:{top.gid}", f"{top.mode & 0o7777:o}",
        )
        return True

    async def _first_packed(self, source: str) -> tarfile.TarInfo:
        try:
            _, out, err = await self._run(
                ["sh", "-c", '"$1" cp "$2" - | head -c 65536', "sh", self.docker, source], None, None
            )
            with tarfile.open(fileobj=io.BytesIO(out.encode()), mode="r|") as tar:
                if (first := tar.next()) is not None:
                    return first
        except (OSError, tarfile.TarError) as exc:
            err = str(exc)
        raise DockerEngineError(message=f"Whose {source} is couldn't be read: {err.strip()[-500:]}", code=502)

    async def has_folder(self, container: str, folder: str) -> bool:
        """Looked at without stopping it. The first byte is enough."""
        wrote, why, _, _ = await self._joined(
            [self.docker, "cp", f"{container}:{folder}/.", "-"], ["head", "-c", "1"], lambda: True
        )
        if wrote != 0 and "could not find the file" in why.lower():
            return False
        if wrote != 0 and "not a directory" in why.lower():
            raise DockerEngineError(message=f"{folder} is a file in the app, not a folder.", code=409)
        return True

    async def bring_from_image(
        self, image: str, folder: str, volume: str, *, enough_room: Callable[[], bool]
    ) -> bool:
        async with self._made_only(image) as made:
            return await self.bring_files(made, folder, volume, enough_room=enough_room)

    async def size_to_bring(self, container: str, folder: str) -> int:
        """No less than ``bring_files`` will copy, but for what the image itself has there: all that
        the container wrote, and the volume that the folder is in."""
        found = _parse_json_objects(await self._docker("inspect", "--size", container))
        seen = found[0] if found else {}
        volumes = [
            str(m["Name"]) for m in seen.get("Mounts") or []
            if m.get("Type") == "volume" and m.get("Name") and (
                f"{folder}/".startswith(f"{m.get('Destination')}/")
                or f"{m.get('Destination')}/".startswith(f"{folder}/")
            )
        ]
        size = int(seen.get("SizeRw") or 0)
        if volumes:
            size += await self.size_of_volumes(
                volumes, name=f"{FILLER}{volumes[0]}-size", image=get_settings().import_helper_image
            )
        return size

    async def remove_stack(self, project: str, *, volumes: bool = False) -> dict[str, Any]:
        project = sanitize_project_name(project)
        logger.info("removing compose stack %s (volumes=%s)", project, volumes)
        args = ["compose", "-p", project, "down", "--remove-orphans"]
        unnamed: list[str] = []
        if volumes:
            args.append("--volumes")
            # A container that measures the volumes would keep them there.
            try:
                await self._docker("rm", "--force", f"{MEASURER}{project}")
            except DockerEngineError:  # There is none.
                pass
            # So would one that fills them. By their whole names: "blog_x" may be another app.
            own = await self.stack_volumes(project)
            await self.remove_named(FILLER, only={f"{FILLER}{v}{end}" for v in own for end in ("", "-size")})
            # A volume that an image declares gets a random name. Each new version takes it over
            # under that name, and Compose then keeps it as if it were somebody else's.
            names = {mount["name"] for mount in await self.stack_mounts(project)}
            unnamed = sorted(name for name in names if _UNNAMED_VOLUME.fullmatch(name))
        # Docker keeps a network that somebody is still on.
        await self._router("disconnect", project)
        try:
            await self._docker(*args)
        except DockerEngineError:
            await self.let_router_in(project)
            raise
        for name in unnamed:
            try:
                await self._docker("volume", "rm", name)
            except DockerEngineError as exc:  # Already gone with the stack, or in use elsewhere.
                logger.info("volume %s of %s was not removed: %s", name, project, exc)
        return {"ok": True, "project": project}

    async def logs(
        self, project: str, *, tail: int = 200, since: str = "", timestamps: bool = False
    ) -> str:
        """The newest ``tail`` lines of each container, no older than ``since`` ("15m", "24h")."""
        project = sanitize_project_name(project)
        args = ["compose", "-p", project, "logs", "--no-color", "--tail", str(tail)]
        if since:
            args += ["--since", since]
        if timestamps:
            args.append("--timestamps")
        return await self._docker(*args)

    async def container_log(self, container: str, *, since: str = "") -> str:
        """All that a container wrote, each line with its time in front, from ``since`` on: such
        a time, that line included."""
        args = ["logs", "--timestamps", *(["--since", since] if since else []), container]
        try:
            rc, out, err = await self._run([self.docker, *args], None, None)
        except OSError as exc:
            raise DockerEngineError(message=f"Docker is not available: {exc}", code=503) from exc
        if rc != 0:
            raise DockerEngineError(message=f"{err.strip()[-500:]} (docker exit {rc})", code=502)
        # Docker gives what the container wrote as errors in the same way.
        return out + err

    async def container_stats(self, container_ids: list[str]) -> list[dict[str, Any]]:
        """A one-shot `docker stats` snapshot (JSON) for specific containers."""
        ids = [cid for cid in container_ids if cid]
        if not ids:
            return []
        out = await self._docker(
            "stats", "--no-stream", "--no-trunc", "--format", "{{json .}}", *ids
        )
        return _parse_json_objects(out)

    async def use_by_stack(self) -> dict[str, Use | None]:
        """What the running containers of each stack use together, asked for once for the whole server.
        ``None`` for a stack with a container that Docker couldn't measure."""
        try:
            async with asyncio.timeout(STATS_SECONDS):
                stacks = await self._running_containers()
                # Naming the containers would fail as soon as one of them stops.
                found = await self._measured()
                if stacks.keys() - found.keys():
                    # Docker gives each two seconds, which can be too little on a busy server.
                    stacks = await self._running_containers()
                    if left := sorted(stacks.keys() - found.keys()):
                        found |= await self._measured(*left)
        except TimeoutError as exc:
            raise DockerEngineError(message="Docker didn't answer in time.", code=504) from exc
        members: dict[str, list[str]] = {}
        for container, stack in stacks.items():
            members.setdefault(stack, []).append(container)
        return {
            stack: Use(round(sum(found[c][0] for c in ids) * 10), round(sum(found[c][1] for c in ids)))
            if all(c in found for c in ids) else None
            for stack, ids in members.items()
        }

    async def _running_containers(self) -> dict[str, str]:
        """Each one's full id, and its stack. Those without a stack are left out."""
        out = await self._docker(
            "ps", "--no-trunc", "--filter", "status=running",
            "--format", '{{.ID}}\t{{.Label "com.docker.compose.project"}}',
        )
        rows = (line.partition("\t") for line in out.splitlines())
        return {container.strip(): stack.strip() for container, _, stack in rows if stack.strip()}

    async def _measured(self, *containers: str) -> dict[str, tuple[float, float]]:
        out = await self._docker("stats", "--no-stream", "--no-trunc", "--format", "{{json .}}", *containers)
        found = {}
        for row in _parse_json_objects(out):
            if (use := percent_and_memory(row)) is not None:
                found[str(row.get("ID") or row.get("Container") or "")] = use
        return found

    async def stats_for_project(self, project: str) -> list[dict[str, Any]]:
        """Live per-container compute snapshot for a compose project (raw docker stats JSON)."""
        containers = await self.stack_ps(project)
        ids = [
            str(c.get("ID") or c.get("Id") or c.get("Name") or "")
            for c in containers
            if (c.get("ID") or c.get("Id") or c.get("Name"))
        ]
        return await self.container_stats(ids)

    # ── Networks ─────────────────────────────────────────────────────────

    async def ensure_network(self, name: str, *, labels: dict[str, str] | None = None) -> None:
        """Create a bridge network unless it already exists (idempotent)."""
        try:
            await self._docker("network", "inspect", name, "--format", "{{.Name}}")
            return
        except DockerEngineError as exc:
            if exc.code == 503:
                raise
        args = ["network", "create", "--driver", "bridge"]
        for key, value in (labels or {}).items():
            args += ["--label", f"{key}={value}"]
        try:
            await self._docker(*args, name)
        except DockerEngineError as exc:
            if "already exists" not in exc.message:
                raise
        logger.info("docker network %s ready", name)

    # ── One-off containers ───────────────────────────────────────────────

    async def run_once(
        self, image: str, args: list[str], *, name: str, mounts: list[Mount],
        env: dict[str, str], network: bool, entrypoint: str = "",
    ) -> tuple[int, str, str]:
        """Run a program in a container of its own, with little of the server's power, and answer
        its exit code, output and errors. ``env`` never shows in the list of processes."""
        if any(mount.folder for mount in mounts):
            await self.refuse_when_old()
        argv = [
            self.docker, "run", "--rm", "--name", name, "--cpus", "1", "--memory", "1g",
            "--network", "bridge" if network else "none",
        ]
        for mount in mounts:
            argv += ["--mount", mount.as_option()]
        for key in env:
            argv += ["-e", key]
        if entrypoint:
            argv += ["--entrypoint", entrypoint]
        try:
            return await self._run([*argv, image, *args], None, env)
        except OSError as exc:
            raise DockerEngineError(message=f"Docker is not available: {exc}", code=503) from exc
        except asyncio.CancelledError:
            # Stopping the docker command doesn't stop its container.
            await self._run([self.docker, "rm", "--force", name], None, None)
            raise

    async def refuse_when_old(self) -> None:
        """Before version 26 Docker mounts the whole volume when only a folder of it is asked for,
        and says nothing."""
        said = (await self._docker("version", "--format", "{{.Server.APIVersion}}")).strip()
        numbers = re.fullmatch(r"(\d+)\.(\d+)", said)
        if numbers is None or (int(numbers[1]), int(numbers[2])) < (1, 45):
            raise DockerTooOld(message="This needs Docker 26 or newer on the server.", code=503)

    async def remove_named(self, prefix: str, *, only: Collection[str] | None = None) -> int:
        """Remove every container whose name starts like this, or ``only`` those of them, running or not."""
        out = await self._docker("ps", "--all", "--filter", f"name=^/?{prefix}", "--format", "{{.Names}}")
        names = [n for n in out.split() if n.startswith(prefix) and (only is None or n in only)]
        if names:
            await self._docker("rm", "--force", *names)
        return len(names)

    # ── Streaming exec (database dumps and restores) ─────────────────────

    async def _exec_piped(
        self, project: str, service: str, script: str, *,
        stdin_path: str | None = None, stdout_path: str | None = None,
    ) -> None:
        project = sanitize_project_name(project)
        argv = [self.docker, "compose", "-p", project, "exec", "-T", service, "sh", "-c", script]
        try:
            rc, err = await self._pipe(argv, stdin_path, stdout_path)
        except OSError as exc:
            raise DockerEngineError(message=f"Docker is not available: {exc}", code=503) from exc
        if rc != 0:
            detail = err.strip() or "command failed"
            raise DockerEngineError(message=f"{detail[-500:]} (exit {rc})", code=502)

    async def exec_to_gzip(self, project: str, service: str, script: str, path: str) -> None:
        """Run ``script`` in the service's container, writing its stdout gzipped to ``path``."""
        await self._exec_piped(project, service, script, stdout_path=path)

    async def exec_from_gzip(self, project: str, service: str, script: str, path: str) -> None:
        """Run ``script`` in the service's container with the gzip file ``path`` as stdin."""
        await self._exec_piped(project, service, script, stdin_path=path)

    async def exec_to_file(self, project: str, service: str, script: str, path: str) -> None:
        """Like ``exec_to_gzip`` but unpacked: two packed files share nothing, however alike they
        were, and backups store only what changed."""
        await self._exec_piped(project, service, script, stdout_path=path)

    async def exec_output(self, project: str, service: str, script: str) -> str:
        """What ``script`` says in the service's container. It must end well."""
        return await self._docker(
            "compose", "-p", sanitize_project_name(project), "exec", "-T", service, "sh", "-c", script
        )

    async def exec_works(self, project: str, service: str, script: str) -> bool:
        """Whether ``script`` ends well in the service's container."""
        argv = [self.docker, "compose", "-p", sanitize_project_name(project), "exec", "-T", service]
        try:
            code, _, _ = await self._run([*argv, "sh", "-c", script], None, None)
        except OSError as exc:
            raise DockerEngineError(message=f"Docker is not available: {exc}", code=503) from exc
        return code == 0

    async def exec_from_file(self, project: str, service: str, script: str, path: str) -> None:
        await self._exec_piped(project, service, script, stdin_path=path)
