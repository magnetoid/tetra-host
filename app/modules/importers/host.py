"""Host-side operations for imports, done through short-lived helper containers.

The panel runs unprivileged (systemd ``ProtectSystem=full``) but is in the ``docker``
group. Coolify's app directory is root-only (mode 0700), so files and volumes are read
and copied by ``docker run --rm`` helpers instead of direct filesystem access. Paths and
names are always passed as separate argv items (never interpolated into a shell string).
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from pathlib import PurePosixPath

import httpx

from app.services.docker_engine import DockerEngine, DockerEngineError

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_SAFE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@-]*$")

# What the names of the helper containers start with.
HELPER = "tetra-import-"
_IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
_PGDATA_CHECK = (
    'set -eu; p="$1"; test -s "$p/PG_VERSION"; test -s "$p/global/pg_control"; '
    'test -d "$p/base"; test -d "$p/pg_wal"; test ! -e "$p/postmaster.pid"; '
    'links=$(find "$p" -type l -print -quit); test -z "$links"; '
)

# A folder that is there from a copy before is emptied first: cp would put the new one inside it.
COPY_FILES = (
    'set -e; for f in "$@"; do '
    'marker=$(find -H "/src/$f" -name PG_VERSION -print -quit); test -z "$marker"; '
    'mkdir -p "/dst/$(dirname "$f")"; '
    'if [ -d "/src/$f" ]; then mkdir -p "/dst/$f"; find "/dst/$f" -mindepth 1 -delete; '
    'cp -a "/src/$f/." "/dst/$f/"; else cp -a "/src/$f" "/dst/$f"; fi; done'
)


def _check_name(value: str) -> str:
    if not _SAFE_NAME.match(value or ""):
        raise DockerEngineError(message=f"Unsafe volume name {value!r}", code=400)
    return value


def _check_ref(value: str) -> str:
    if not _SAFE_REF.match(value or ""):
        raise DockerEngineError(message=f"Unsafe image reference {value!r}", code=400)
    return value


def _check_rel(rel: str) -> str:
    path = PurePosixPath(rel)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise DockerEngineError(message=f"Unsafe relative path {rel!r}", code=400)
    return path.as_posix()


def _check_dir(path: str) -> str:
    p = PurePosixPath(path)
    if not p.is_absolute() or ".." in p.parts or ":" in path:
        raise DockerEngineError(message=f"Unsafe host directory {path!r}", code=400)
    return p.as_posix()


# Run inside the trial network; no published port or host-side HTTP client.
_TRIAL_PROBE = r'''if [ "$3" = tcp ]; then
    nc -z -w 2 "$1" "$2" && printf 'tcp\n'
else
    printf 'GET / HTTP/1.1\r\nHost: %s\r\nX-Forwarded-Proto: https\r\nConnection: close\r\n\r\n' "$3" |
        nc -w 2 "$1" "$2" | awk 'NR == 1 && $1 ~ /^HTTP\/1\.[01]$/ && $2 ~ /^[234][0-9][0-9]$/ {print "http:" $2; exit}'
fi'''

_TRIAL_COPY = r'''set -eu
for f in "$@"; do
    p="/src/$f"
    test -f "$p"
    test "$(readlink -f "$p")" = "$p"
    test "$(stat -c %h "$p")" = 1
    test "${f##*/}" != PG_VERSION
done
test ! -e "/dst/$trial" && test ! -L "/dst/$trial"
mkdir -m 700 "/dst/$trial"
for f in "$@"; do
    mkdir -p "/dst/$trial/files/$(dirname "$f")"
    cp -p "/src/$f" "/dst/$trial/files/$f"
done'''


class HostOps:
    def __init__(self, engine: DockerEngine, *, helper_image: str) -> None:
        self.engine = engine
        self.helper_image = _check_ref(helper_image)

    async def _run(self, *mounts_and_cmd: str) -> str:
        name = f"{HELPER}{uuid.uuid4().hex[:12]}"
        return await self.engine._docker(
            "run", "--rm", "--name", name, "--network", "none", *mounts_and_cmd
        )

    async def ensure_trial_network_free(self, network: str, project: str) -> None:
        # Docker 28 implements isolated bridge gateway mode. Do not fall back
        # to an internal bridge with a host-facing gateway on older daemons.
        raw = await self.engine._docker("version", "--format", "{{.Server.Version}}")
        version = re.match(r"^(\d+)\.", raw.strip())
        if not version or int(version[1]) < 28:
            raise DockerEngineError(message="PostgreSQL trial requires Docker Engine 28 or newer.", code=409)
        networks = await self.engine._docker("network", "ls", "--format", "{{.Name}}")
        containers = await self.engine._docker(
            "ps", "--all", "--quiet", "--filter", f"label=com.docker.compose.project={project}"
        )
        if network in networks.splitlines() or containers.strip():
            raise DockerEngineError(message="Remove the existing trial stack and network before staging.", code=409)

    async def verify_trial_network(self, network: str, project: str) -> None:
        try:
            (info,) = json.loads(await self.engine._docker("network", "inspect", _check_name(network)))
            if not (
                info["Name"] == network and info["Driver"] == "bridge" and info["Scope"] == "local"
                and info["Internal"] is True and info["EnableIPv6"] is False
                and info["Options"]["com.docker.network.bridge.gateway_mode_ipv4"] == "isolated"
                and info["Labels"]["com.docker.compose.project"] == project and not info["Containers"]
            ):
                raise ValueError
        except (DockerEngineError, TypeError, ValueError, KeyError) as exc:
            raise DockerEngineError(message="Could not verify the isolated PostgreSQL trial network.", code=409) from exc

    async def verify_plain_volume(self, name: str) -> None:
        try:
            (info,) = json.loads(await self.engine._docker("volume", "inspect", _check_name(name)))
            if not (info["Name"] == name and info["Driver"] == "local" and info["Scope"] == "local"
                    and info["Options"] in (None, {})):
                raise ValueError
        except (DockerEngineError, TypeError, ValueError, KeyError) as exc:
            raise DockerEngineError(message="PostgreSQL trial requires plain local volumes.", code=409) from exc

    async def copy_trial_files(self, source: str, rels: list[str], stacks: str, project: str) -> None:
        if rels:
            try:
                await self._run(
                    "--pull=never", "-v", f"{_check_dir(source)}:/src:ro", "-v", f"{_check_dir(stacks)}:/dst",
                    "-e", f"trial={_check_name(project)}", self.helper_image, "sh", "-c", _TRIAL_COPY,
                    "sh", *(_check_rel(r) for r in rels),
                )
            except DockerEngineError as exc:
                raise DockerEngineError(message="Trial config must be regular, unlinked files and the destination fresh.", code=409) from exc

    async def probe_trial(self, network: str, service: str, port: int, vhost: str | None) -> str:
        if not 1 <= port <= 65535 or (vhost and not re.fullmatch(r"[A-Za-z0-9.-]+", vhost)):
            raise DockerEngineError(message="Invalid PostgreSQL trial probe target.", code=409)
        name = f"{HELPER}{uuid.uuid4().hex[:12]}"
        try:
            result = await asyncio.wait_for(self.engine._docker(
                "run", "--rm", "--name", name, "--pull=never", "--network", _check_name(network),
                "--dns", "127.0.0.1", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
                "--read-only", "--log-driver", "none", self.helper_image,
                "timeout", "4", "sh", "-c", _TRIAL_PROBE, "sh", _check_name(service), str(port), vhost or "tcp",
            ), 6)
        except (TimeoutError, DockerEngineError):
            return "closed"
        status = result.strip()
        return status if re.fullmatch(r"tcp|http:[234]\d\d", status) else "closed"

    async def stop_helpers(self) -> None:
        """One goes on copying when the panel that started it is gone."""
        await self.engine.remove_named(HELPER)

    async def read_file(self, host_dir: str, rel: str, *, missing_ok: bool = False) -> str:
        host_dir, rel = _check_dir(host_dir), _check_rel(rel)
        try:
            return await self._run(
                "-v", f"{host_dir}:/src:ro", self.helper_image, "cat", f"/src/{rel}"
            )
        except DockerEngineError:
            if missing_ok:
                return ""
            raise

    async def copy_files(self, src_dir: str, rels: list[str], dst_dir: str) -> None:
        if not rels:
            return
        src_dir, dst_dir = _check_dir(src_dir), _check_dir(dst_dir)
        safe = [_check_rel(r) for r in rels]
        await self._run(
            "-v", f"{src_dir}:/src:ro", "-v", f"{dst_dir}:/dst",
            self.helper_image, "sh", "-c", COPY_FILES, "sh", *safe,
        )

    async def remove_dir(self, parent: str, rel: str) -> None:
        """What the helpers wrote belongs to root, so one of them takes it away too."""
        parent, rel = _check_dir(parent), _check_rel(rel)
        await self._run("-v", f"{parent}:/dst", self.helper_image, "rm", "-rf", f"/dst/{rel}")

    async def volume_exists(self, name: str) -> bool:
        try:
            await self.engine._docker("volume", "inspect", _check_name(name))
            return True
        except DockerEngineError:
            return False

    async def volume_size(self, name: str) -> int | None:
        if not await self.volume_exists(name):
            return None
        out = await self._run("-v", f"{_check_name(name)}:/v:ro", self.helper_image, "du", "-sk", "/v")
        try:
            return int(out.split()[0]) * 1024
        except (IndexError, ValueError):
            return None

    async def verify_restore(self, name: str, labels: dict[str, str]) -> None:
        name = _check_name(name)
        try:
            (info,) = json.loads(await self.engine._docker("volume", "inspect", name))
            if (
                info["Name"] != name or info["Driver"] != "local" or info["Scope"] != "local"
                or info["Options"] not in (None, {})
                or any((info["Labels"] or {}).get(k) != v for k, v in labels.items())
            ):
                raise ValueError
            attached = await self.engine._docker("ps", "--all", "--quiet", "--filter", f"volume={name}")
            if attached.strip():
                raise ValueError
            await self._run(
                "--mount", f"type=volume,src={name},dst=/pg,readonly,volume-nocopy",
                self.helper_image, "sh", "-c", _PGDATA_CHECK, "sh", "/pg",
            )
        except (DockerEngineError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise DockerEngineError(
                message="PostgreSQL stage requires a verified, detached restore for this tenant/run/source.",
                code=409,
            ) from exc

    async def running_image(self, project: str, service: str) -> str:
        out = await self.engine._docker(
            "ps", "--quiet", "--no-trunc", "--filter", f"label=com.docker.compose.project={project}",
            "--filter", f"label=com.docker.compose.service={service}",
        )
        ids = out.split()
        if len(ids) != 1 or not re.fullmatch(r"[0-9a-f]{64}", ids[0]):
            raise DockerEngineError(message="Expected one running Kong container.", code=409)
        raw = await self.engine._docker(
            "container", "inspect", "--format", "[{{json .State.Running}},{{json .Image}}]", ids[0],
        )
        try:
            running, image = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise DockerEngineError(message="Cannot inspect the running Kong image.", code=409) from exc
        if running is not True or not isinstance(image, str):
            raise DockerEngineError(message="Cannot inspect the running Kong image.", code=409)
        await self.verify_image_id(image)
        return image

    async def verify_image_id(self, image: str) -> None:
        if not _IMAGE_ID.fullmatch(image) or (await self.engine._docker(
            "image", "inspect", "--format", "{{.Id}}", image,
        )).strip() != image:
            raise DockerEngineError(message="Cannot verify the exact local Kong image ID.", code=409)

    async def copy_restore(self, source: str, target: str, labels: dict[str, str]) -> None:
        await self.verify_restore(source, labels)
        target = _check_name(target)
        # The copy empties its target. Do not touch an existing or shared volume.
        if target in await self.engine.existing_volumes([target]):
            raise DockerEngineError(message="Remove the old PostgreSQL trial volume before restaging.", code=409)
        await self.copy_volume(source, target, postgres_restore=True)

    async def copy_volume(self, source: str, target: str, *, postgres_restore: bool = False) -> None:
        """Replace ``target``'s contents with an exact copy of ``source`` (ownership kept)."""
        source, target = _check_name(source), _check_name(target)
        if source == target:
            raise DockerEngineError(message="Refusing to copy a volume onto itself", code=400)
        if not await self.volume_exists(source):
            raise DockerEngineError(message=f"Source volume {source} does not exist", code=404)
        await self.engine._docker("volume", "create", target)
        script = "set -e; find /to -mindepth 1 -delete; cp -a /from/. /to/"
        if postgres_restore:
            script = _PGDATA_CHECK + script
        else:
            # Additional protection for PGDATA hidden behind an unrecognized image/layout.
            script = (
                'set -eu; marker=$(find /from -name PG_VERSION -print -quit); '
                'test -z "$marker"; ' + script
            )
        await self._run(
            "-v", f"{source}:/from:ro", "-v", f"{target}:/to",
            self.helper_image, "sh", "-c", script, "sh", "/from",
        )

    async def remove_volume(self, name: str) -> None:
        if await self.volume_exists(name):
            await self.engine._docker("volume", "rm", _check_name(name))

    async def route_port(self, ref: str) -> int | None:
        """Inspect local metadata only; never pull, run or guess among ports."""
        try:
            raw = await self.engine._docker(
                "image", "inspect", "--format", "{{json .Config.ExposedPorts}}", _check_ref(ref)
            )
            exposed = json.loads(raw)
        except (DockerEngineError, ValueError):
            return None
        if not isinstance(exposed, dict) or len(exposed) != 1:
            return None
        match = re.fullmatch(r"([1-9][0-9]{0,4})/tcp", next(iter(exposed)))
        if not match:
            return None
        port = int(match[1])
        return port if port <= 65535 else None

    async def image_exists(self, ref: str) -> bool:
        try:
            await self.engine._docker("image", "inspect", "--format", "{{.Id}}", _check_ref(ref))
            return True
        except DockerEngineError:
            return False

    async def tag_image(self, source: str, target: str) -> None:
        await self.engine._docker("tag", _check_ref(source), _check_ref(target))

    async def coolify_proxy_url(self) -> str | None:
        """Loopback HTTPS address of Coolify's Traefik (``docker port coolify-proxy 443``)."""
        try:
            out = await self.engine._docker("port", "coolify-proxy", "443/tcp")
        except DockerEngineError:
            return None
        for line in out.splitlines():
            addr = line.strip()
            if addr.startswith("0.0.0.0:"):
                addr = "127.0.0.1:" + addr.split(":", 1)[1]
            if re.fullmatch(r"127\.0\.0\.1:\d+", addr):
                return f"https://{addr}"
        return None


def _vhost_headers(vhost: str | None) -> dict[str, str]:
    # The app sits behind TLS-terminating proxies; say so, or it may redirect to https.
    return {"Host": vhost, "X-Forwarded-Proto": "https"} if vhost else {}


async def probe_port(
    port: int, *, vhost: str | None = None, host: str = "127.0.0.1", timeout: float = 5.0
) -> str:
    """Classify what answers on a local port: ``http:<status>``, ``tcp`` or ``closed``.

    ``vhost`` sends that Host header (for apps that only answer their own hostnames).
    """
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return "closed"
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(
                f"http://{host}:{port}/", headers=_vhost_headers(vhost), follow_redirects=False
            )
        return f"http:{response.status_code}"
    except httpx.HTTPError:
        return "tcp"


async def probe_upstream(url: str, vhost: str, *, timeout: float = 10.0) -> str:
    """What ``vhost`` answers through a local proxy (Coolify's Traefik): ``http:<status>``."""
    try:
        async with httpx.AsyncClient(timeout=timeout, verify=False) as client:  # noqa: S501 — loopback
            response = await client.get(
                f"{url.rstrip('/')}/", headers=_vhost_headers(vhost), follow_redirects=False
            )
        return f"http:{response.status_code}"
    except httpx.HTTPError:
        return "closed"
