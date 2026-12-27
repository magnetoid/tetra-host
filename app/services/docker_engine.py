"""Tetra Engine — talks to the Docker Engine directly (no Coolify in the data path).

Container/stack lifecycle is driven through the ``docker`` / ``docker compose`` CLIs over an
**injectable async command runner**, so the engine is fully unit-testable in-process without a
running Docker daemon (mirrors how ``tetra_cli`` injects an httpx transport). The real runner
shells out to ``docker``; tests inject a fake runner that records argv/stdin and returns canned
output.
"""

import asyncio
import gzip
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import IO, Any

from app.config import get_settings
from app.services.child_env import child_env
from app.services.compose_guard import volume_names
from app.services.compute import percent_and_memory

logger = logging.getLogger(__name__)

# (argv, stdin, env) -> (returncode, stdout, stderr)
CommandRunner = Callable[[list[str], str | None, dict[str, str] | None], Awaitable[tuple[int, str, str]]]

# (argv, file to stream into stdin, file to write stdout into) -> (returncode, stderr). Files that
# end in .gz are packed.
PipeRunner = Callable[[list[str], str | None, str | None], Awaitable[tuple[int, str]]]

_CHUNK = 1 << 16

_PROJECT_SANITIZE = re.compile(r"[^a-z0-9_-]+")
# The port in "{{upstreams 3000}}" and in "blog-app-1:3000".
_UPSTREAM_PORT = re.compile(r"[ :](\d+)(?:}}|$)")
_EDGE_LINE = (
    '{"name":{{json .Names}},"stack":{{json (.Label "com.docker.compose.project")}},'
    '"state":{{json .State}},"sites":{{json (.Label "tetra")}},'
    '"proxy":{{json (.Label "tetra.reverse_proxy")}},"log":{{json (.Label "tetra.log.format")}}}'
)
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
# Before the name of a stack: the container that measures its volumes.
MEASURER = "tetra-size-"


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
        docker_bin: str = "docker",
    ) -> None:
        self._run = runner or _default_runner
        self._pipe = pipe_runner or _default_pipe_runner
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

    async def deploy_stack(
        self, project: str, compose_yaml: str, env: dict[str, str] | None = None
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
        await self._docker(
            "compose", "-p", project, "-f", "-", "--env-file", "/dev/null",
            "up", "-d", "--remove-orphans",
            stdin=compose_yaml, env=env,
        )
        return {"ok": True, "project": project}

    async def deploy_public_stack(
        self, project: str, compose_yaml: str, env: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """One that visitors open: the router joins the app's own network. Before too, so that a
        new version of an app that runs has no moment without it."""
        await self.let_router_in(project)
        result = await self.deploy_stack(project, compose_yaml, env)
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

    async def list_stacks(self) -> list[dict[str, Any]]:
        try:
            out = await asyncio.wait_for(
                self._docker("compose", "ls", "--all", "--format", "json"), LIST_STACKS_SECONDS
            )
        except TimeoutError as exc:
            logger.warning("docker compose ls didn't answer within %ss", LIST_STACKS_SECONDS)
            raise DockerEngineError(message="Docker didn't answer in time.", code=504) from exc
        return _parse_json_objects(out)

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

    async def remove_named(self, prefix: str) -> int:
        """Remove every container whose name starts like this, running or not."""
        out = await self._docker("ps", "--all", "--filter", f"name=^/?{prefix}", "--format", "{{.Names}}")
        names = [name for name in out.split() if name.startswith(prefix)]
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
