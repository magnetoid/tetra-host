"""Rewrite a Coolify-rendered compose project into a self-contained Tetra Engine stack.

Coolify writes each application's compose file and ``.env`` to
``/data/coolify/applications/<uuid>/``. That compose depends on Coolify: its external
network, Traefik/Caddy labels, uuid-suffixed container names, ``build:`` contexts on
disk, ``env_file: .env`` and ``${VAR}`` interpolation. This module turns it into a
plain compose document the engine can run with ``docker compose -f -``:

* every ``${...}`` is resolved here from the ``.env`` (never from the panel's own
  process environment), and literal ``$`` is re-escaped as ``$$``;
* ``env_file`` is folded into ``environment`` (``environment`` wins, as in compose);
* Coolify labels, ``container_name`` and external networks are dropped, and references
  to the old container names are rewritten to service names;
* ``build:`` is dropped in favour of the image Coolify already built;
* named volumes are renamed to the target project, bind mounts from the Coolify app
  directory are re-pointed at the engine's files directory;
* published host ports can be shifted (for a side-by-side trial copy) and services can
  be excluded (background workers that must not run twice);
* services Coolify exposes only through its Traefik proxy (labels, no host port) are
  reported as ``Route`` s, and can be published on a loopback port chosen by the caller
  so the box's nginx can proxy to them directly.

Everything here is pure: no Docker, no I/O. ``ImportPlan`` lists what the host side
has to do (images to keep, volumes and files to copy, ports to probe).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

import yaml

_COOLIFY_LABEL_PREFIXES = ("coolify.", "traefik.", "caddy")
_VAR_NAME = r"[A-Za-z_][A-Za-z0-9_]*"


class ComposeImportError(ValueError):
    """The source compose uses something the importer cannot carry over safely."""


class MissingRoutePort(ComposeImportError):
    def __init__(self, service: str, image: str, *, postgres_stack: bool = False):
        self.postgres_stack = postgres_stack
        self.service = service
        self.image = image
        super().__init__(f"Service {service} has an ambiguous route port; specify expose or a Traefik port.")


@dataclass(frozen=True)
class PortMap:
    service: str
    host_ip: str
    host_port: int
    container_port: str
    protocol: str = "tcp"


@dataclass(frozen=True)
class Route:
    """A service reachable only through Coolify's proxy, and the hostnames it serves."""

    service: str
    container_port: int
    hosts: tuple[str, ...]


@dataclass(frozen=True)
class VolumeMap:
    key: str
    source_name: str
    target_name: str


@dataclass(frozen=True)
class BindMap:
    service: str
    source_path: str
    rel_path: str
    target_path: str


@dataclass
class ImportPlan:
    services: list[str] = field(default_factory=list)
    locally_built: dict[str, str] = field(default_factory=dict)  # service -> image ref
    images: dict[str, str] = field(default_factory=dict)  # service -> image ref (as rewritten)
    ports: list[PortMap] = field(default_factory=list)
    volumes: list[VolumeMap] = field(default_factory=list)
    binds: list[BindMap] = field(default_factory=list)
    background: list[str] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    postgres_keys: set[str] = field(default_factory=set)
    postgres_services: set[str] = field(default_factory=set)
    kong_services: set[str] = field(default_factory=set)


def image_repository(ref: str) -> str:
    return ref.split("@", 1)[0].rsplit("/", 1)[-1].split(":", 1)[0].lower()


def _postgres_image(ref: str) -> bool:
    return image_repository(ref) in {"postgres", "postgresql", "postgis", "timescaledb", "timescaledb-ha"}


def _postgres_path(path: str) -> bool:
    return path == "/var/lib/postgresql" or path.startswith("/var/lib/postgresql/")


# ── .env + interpolation ────────────────────────────────────────────────────


def parse_env_file(text: str) -> dict[str, str]:
    """Parse a dotenv file the way compose does for the common cases.

    Supports ``KEY=value``, ``export KEY=value``, comments and blank lines,
    single-quoted (literal) and double-quoted (``\\n``/``\\"``/``\\\\`` escapes) values.
    """
    env: dict[str, str] = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not re.fullmatch(_VAR_NAME, key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1]
        elif len(value) >= 2 and value[0] == value[-1] == '"':
            value = (
                value[1:-1]
                .replace("\\\\", "\0")
                .replace("\\n", "\n")
                .replace('\\"', '"')
                .replace("\0", "\\")
            )
        else:
            # Unquoted: an inline comment needs whitespace before '#'.
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        env[key] = value
    return env


def _find_closing(text: str, start: int) -> int:
    """Index of the '}' closing the '${' whose body starts at ``start``."""
    depth = 1
    i = start
    while i < len(text):
        if text.startswith("${", i):
            depth += 1
            i += 2
            continue
        if text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ComposeImportError(f"Unterminated '${{' in {text!r}")


def interpolate(text: str, env: dict[str, str], missing: set[str] | None = None) -> str:
    """Resolve compose-style interpolation against ``env`` only.

    Handles ``$$``, ``$VAR``, ``${VAR}``, ``${VAR:-d}``, ``${VAR-d}``, ``${VAR:+a}``,
    ``${VAR+a}``, ``${VAR:?e}``, ``${VAR?e}``, with nested interpolation in the
    default/alternative. Unset variables resolve to "" and are added to ``missing``.
    """
    out: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch != "$":
            out.append(ch)
            i += 1
            continue
        if text.startswith("$$", i):
            out.append("$")
            i += 2
            continue
        if text.startswith("${", i):
            end = _find_closing(text, i + 2)
            body = text[i + 2 : end]
            match = re.match(rf"({_VAR_NAME})(:?[-+?])?(.*)\Z", body, re.S)
            if not match:
                raise ComposeImportError(f"Invalid interpolation '${{{body}}}'")
            name, op, rest = match.group(1), match.group(2), match.group(3)
            if op is None and rest:
                raise ComposeImportError(f"Invalid interpolation '${{{body}}}'")
            is_set = name in env
            value = env.get(name, "")
            empty = value == ""
            if op in (":-", "-"):
                use_default = not is_set or (op == ":-" and empty)
                out.append(interpolate(rest, env, missing) if use_default else value)
            elif op in (":+", "+"):
                use_alt = is_set and not (op == ":+" and empty)
                out.append(interpolate(rest, env, missing) if use_alt else "")
            elif op in (":?", "?"):
                if not is_set or (op == ":?" and empty):
                    raise ComposeImportError(
                        f"Required variable {name} is not set: {interpolate(rest, env)}"
                    )
                out.append(value)
            else:
                if not is_set and missing is not None:
                    missing.add(name)
                out.append(value)
            i = end + 1
            continue
        match = re.match(_VAR_NAME, text[i + 1 :])
        if match:
            name = match.group(0)
            if name not in env and missing is not None:
                missing.add(name)
            out.append(env.get(name, ""))
            i += 1 + len(name)
            continue
        out.append("$")
        i += 1
    return "".join(out)


def _map_strings(node: Any, fn) -> Any:
    if isinstance(node, str):
        return fn(node)
    if isinstance(node, list):
        return [_map_strings(item, fn) for item in node]
    if isinstance(node, dict):
        return {key: _map_strings(value, fn) for key, value in node.items()}
    return node


# ── per-key rewrites ─────────────────────────────────────────────────────────


def _environment_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return {str(k): ("" if v is None else v) for k, v in value.items()}
    if isinstance(value, list):
        env: dict[str, Any] = {}
        for item in value:
            key, sep, val = str(item).partition("=")
            env[key] = val if sep else ""
        return env
    raise ComposeImportError("Unsupported 'environment' format")


def _filter_labels(labels: Any) -> Any:
    if isinstance(labels, dict):
        kept = {k: v for k, v in labels.items() if not str(k).startswith(_COOLIFY_LABEL_PREFIXES)}
        return kept or None
    if isinstance(labels, list):
        kept = [x for x in labels if not str(x).split("=", 1)[0].startswith(_COOLIFY_LABEL_PREFIXES)]
        return kept or None
    return labels


def _parse_port(service: str, entry: Any) -> PortMap | None:
    """Return the published mapping for a port entry (None for container-only ports)."""
    if isinstance(entry, dict):
        published = entry.get("published")
        if published in (None, ""):
            return None
        return PortMap(
            service=service,
            host_ip=str(entry.get("host_ip") or ""),
            host_port=int(str(published)),
            container_port=str(entry.get("target")),
            protocol=str(entry.get("protocol") or "tcp"),
        )
    spec = str(entry)
    protocol = "tcp"
    if "/" in spec:
        spec, protocol = spec.rsplit("/", 1)
    parts = spec.rsplit(":", 2) if not spec.startswith("[") else spec.split("]:", 1)
    if spec.startswith("["):  # [ipv6]:host:container
        host_ip = parts[0] + "]"
        host_port, _, container = parts[1].partition(":")
    elif len(parts) == 3:
        host_ip, host_port, container = parts
    elif len(parts) == 2:
        host_ip, (host_port, container) = "", parts
    else:
        return None
    if "-" in host_port:
        raise ComposeImportError(f"Port ranges are not supported ({service}: {entry})")
    return PortMap(service, host_ip, int(host_port), container, protocol)


def _format_port(port: PortMap, host_port: int) -> str:
    prefix = f"{port.host_ip}:" if port.host_ip else ""
    suffix = "" if port.protocol == "tcp" else f"/{port.protocol}"
    return f"{prefix}{host_port}:{port.container_port}{suffix}"


def _is_named_volume(source: str) -> bool:
    return bool(source) and not source.startswith(("/", ".", "~")) and "/" not in source


def _clean_volume_key(key: str, source_project: str) -> str:
    prefix = f"{source_project}_"
    return key[len(prefix):] if key.startswith(prefix) else key


def _rel_within(path: str, root: str) -> str | None:
    p, r = PurePosixPath(path), PurePosixPath(root)
    try:
        rel = p.relative_to(r)
    except ValueError:
        return None
    if ".." in rel.parts or not rel.parts:
        return None
    return rel.as_posix()


def _references(text: str, name: str) -> bool:
    return re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text) is not None


_HOST_RULE = re.compile(r"Host\(([^)]*)\)")
_BACKTICKED = re.compile(r"`([^`]+)`")
_TRAEFIK_ROUTER_RULE = re.compile(r"^traefik\.http\.routers\.[^.]+\.rule$")
_TRAEFIK_LB_PORT = re.compile(r"^traefik\.http\.services\.[^.]+\.loadbalancer\.server\.port$")


def _labels_dict(labels: Any) -> dict[str, str]:
    if isinstance(labels, dict):
        return {str(k): "" if v is None else str(v) for k, v in labels.items()}
    if isinstance(labels, list):
        out: dict[str, str] = {}
        for item in labels:
            key, _, value = str(item).partition("=")
            out[key.strip()] = value.strip()
        return out
    return {}


def detect_routes(services: dict[str, Any], image_ports: dict[str, int] | None = None) -> list[Route]:
    """Services routed by Coolify's Traefik labels (hostnames + container port).

    Coolify renders one router per hostname and scheme, all pointing at the same
    ``loadbalancer.server.port``. A service with routers but no such port falls back to
    a single ``expose`` entry, then a unique local image TCP port if neither is set.
    """
    routes: list[Route] = []
    for name, svc in services.items():
        if not isinstance(svc, dict):
            continue
        labels = _labels_dict(svc.get("labels"))
        hosts: list[str] = []
        for key, value in labels.items():
            if _TRAEFIK_ROUTER_RULE.match(key):
                for group in _HOST_RULE.findall(value):
                    for host in _BACKTICKED.findall(group):
                        if host not in hosts:
                            hosts.append(host)
        if not hosts:
            continue
        ports = {value for key, value in labels.items() if _TRAEFIK_LB_PORT.match(key)}
        if not ports:
            exposed = [str(p).split("/", 1)[0] for p in svc.get("expose") or []]
            if not exposed:
                image = svc.get("image")
                if not isinstance(image, str) or image not in (image_ports or {}):
                    raise MissingRoutePort(name, image if isinstance(image, str) else "")
                ports = {str((image_ports or {})[image])}
            elif len(exposed) == 1:
                ports = set(exposed)
        if len(ports) != 1 or not next(iter(ports)).isdigit():
            raise ComposeImportError(
                f"Service {name} is routed by Coolify but its container port is ambiguous "
                f"({sorted(ports) or 'none'})."
            )
        routes.append(Route(name, int(next(iter(ports))), tuple(hosts)))
    return sorted(routes, key=lambda r: r.service)


def detect_background(services: dict[str, Any]) -> list[str]:
    """Services that publish no port and that no other service refers to.

    These are workers (mail senders, pollers, cron runners). A trial copy must not run
    them next to the live stack, or they would act twice on shared side effects.
    """
    def _without_coolify_env(svc: Any) -> Any:
        # Coolify injects SERVICE_NAME_*/SERVICE_URL_*/COOLIFY_* into every service; those
        # mention every sibling and say nothing about real dependencies.
        if not isinstance(svc, dict):
            return svc
        env = _environment_dict(svc.get("environment"))
        kept = {k: v for k, v in env.items() if not k.startswith(("SERVICE_", "COOLIFY_"))}
        return {**svc, "environment": kept}

    background: list[str] = []
    for name, svc in services.items():
        if not isinstance(svc, dict) or svc.get("ports"):
            continue
        others = yaml.safe_dump(
            {k: _without_coolify_env(v) for k, v in services.items() if k != name},
            sort_keys=True,
        )
        if not _references(others, name):
            background.append(name)
    return sorted(background)


# ── main entry point ─────────────────────────────────────────────────────────


TRIAL_NETWORK = "import_trial"

# Allow named storage and copied config only. New Compose features are not
# implicitly trusted: many can grant host access or trigger daemon-side I/O.
_TRIAL_FIELDS = set("""
image build container_name restart ports expose env_file environment depends_on
networks labels volumes command entrypoint healthcheck user working_dir init
read_only stop_grace_period stop_signal shm_size mem_limit cpus pids_limit
platform hostname pull_policy
""".split())


def _isolate_trial(doc, plan, original, source_dir):
    if doc.keys() - {"services", "volumes", "networks", "version", "name"}:
        raise ComposeImportError("Unsupported top-level Compose features in PostgreSQL trial.")
    for name, svc in doc["services"].items():
        raw = original[name]
        if raw.keys() - _TRIAL_FIELDS or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
            raise ComposeImportError(f"{name}: unsupported service features in PostgreSQL trial.")
        if name in plan.background and name not in plan.postgres_services and not any(r.service == name for r in plan.routes):
            raise ComposeImportError(f"{name}: exclude unreferenced background services from PostgreSQL trial.")
        for mount in raw.get("volumes") or []:
            error = ComposeImportError(f"{name}: trial requires plain named volumes or read-only app files.")
            if isinstance(mount, dict):
                if mount.keys() - {"type", "source", "target", "read_only"}:
                    raise error
                kind, src, dst, ro = (mount.get(k) for k in ("type", "source", "target", "read_only"))
            elif isinstance(mount, str):
                parts = mount.split(":")
                if len(parts) not in (2, 3) or (len(parts) == 3 and parts[2] not in ("ro", "rw")):
                    raise error
                src, dst = parts[:2]
                kind, ro = ("volume" if _is_named_volume(src) else "bind"), len(parts) == 3 and parts[2] == "ro"
            else:
                raise error
            if not isinstance(src, str) or not isinstance(dst, str):
                raise error
            path = PurePosixPath(dst)
            if not path.is_absolute() or ".." in path.parts or len(path.parts) < 2 or any(
                path.is_relative_to(p) for p in ("/proc", "/sys", "/dev", "/run", "/var/run", "/etc")
            ):
                raise error
            if kind == "volume" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", src):
                continue
            host = f"{source_dir.rstrip('/')}/{src[2:]}" if src.startswith("./") else src
            if kind != "bind" or ro is not True or not _rel_within(host, source_dir):
                raise error
        # Bind file paths and volume keys are importer-managed, not DNS references.
        for key in ("ports", "labels", "hostname"):
            svc.pop(key, None)
        svc.update(networks=[TRIAL_NETWORK], pull_policy="never", dns=["127.0.0.1"],
                   security_opt=["no-new-privileges:true"], cap_drop=["NET_RAW"],
                   logging={"driver": "local"})
    doc.pop("name", None)
    doc["networks"] = {TRIAL_NETWORK: {
        "driver": "bridge", "internal": True, "enable_ipv6": False,
        "driver_opts": {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"},
    }}
    plan.routes = [r for r in plan.routes if r.service in doc["services"]]


def build_stack(
    source_yaml: str,
    env_text: str,
    *,
    source_project: str,
    source_dir: str,
    project: str,
    files_dir: str,
    port_offset: int = 0,
    trial: bool = False,
    exclude: tuple[str, ...] | list[str] = (),
    image_overrides: dict[str, str] | None = None,
    image_ports: dict[str, int] | None = None,
    local_only_images: tuple[str, ...] | list[str] = (),
    publish: dict[str, int] | None = None,
) -> tuple[str, ImportPlan]:
    """Return ``(compose_yaml, plan)`` for running the source app as ``project``.

    ``publish`` maps routed services (see ``detect_routes``) to the loopback host port
    they get on the engine; the port is shifted by ``port_offset`` like any other.
    """
    try:
        doc = yaml.safe_load(source_yaml)
    except yaml.YAMLError as exc:
        raise ComposeImportError(f"Source compose is not valid YAML: {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("services"), dict):
        raise ComposeImportError("Source compose has no services.")

    if "include" in doc or any(isinstance(s, dict) and "extends" in s for s in doc["services"].values()):
        raise ComposeImportError("Compose include and extends cannot be safely classified for import.")
    env = parse_env_file(env_text)
    missing: set[str] = set()
    dollar_keys = sorted(k for k, v in env.items() if "$" in v)
    doc = _map_strings(doc, lambda s: interpolate(s, env, missing))
    plan = ImportPlan()
    if missing:
        plan.warnings.append(
            "Unset variables resolved to empty: " + ", ".join(sorted(missing))
        )
    if dollar_keys:
        plan.warnings.append(
            "These .env values contain '$' and are passed literally (compose may have "
            "interpolated them): " + ", ".join(dollar_keys)
        )

    services: dict[str, Any] = doc["services"]
    original_services = {k: dict(v) for k, v in services.items() if isinstance(v, dict)}
    top_networks: dict[str, Any] = doc.get("networks") or {}
    top_volumes: dict[str, Any] = doc.get("volumes") or {}
    external_networks = {
        name for name, spec in top_networks.items() if isinstance(spec, dict) and spec.get("external")
    }
    # Classify the mounts before route fallback so the caller knows whether to pin Kong.
    try:
        plan.routes = detect_routes(services, image_ports)
    except MissingRoutePort as exc:
        missing_route = exc
    else:
        missing_route = None
    routed = {r.service: r for r in plan.routes}
    for name, host_port in (publish or {}).items():
        if missing_route is not None:
            break
        if name not in routed:
            raise ComposeImportError(f"Cannot publish {name}: it is not routed by Coolify.")
        svc = services[name]
        svc["ports"] = [*(svc.get("ports") or []), f"127.0.0.1:{int(host_port)}:{routed[name].container_port}"]
    plan.background = detect_background(services)
    excluded = sorted(set(exclude))
    unknown = [name for name in excluded if name not in services]
    if unknown:
        raise ComposeImportError(f"Cannot exclude unknown services: {', '.join(unknown)}")
    plan.excluded = excluded

    container_names: dict[str, str] = {}
    used_volume_keys: set[str] = set()
    overrides = image_overrides or {}

    for name, svc in services.items():
        if not isinstance(svc, dict):
            raise ComposeImportError(f"Service {name} is not a mapping.")
        if svc.get("container_name"):
            container_names[str(svc.pop("container_name"))] = name

        if "build" in svc:
            svc.pop("build")
            if not svc.get("image"):
                raise ComposeImportError(
                    f"Service {name} is built from source but has no image tag to reuse."
                )
            plan.locally_built[name] = str(svc["image"])
        original_image = str(svc.get("image") or "")
        postgres = _postgres_image(original_image)
        if postgres:
            plan.postgres_services.add(name)
        if image_repository(original_image) in {"kong", "kong-gateway"}:
            plan.kong_services.add(name)
        if name in overrides:
            svc["image"] = overrides[name]
        if name in local_only_images:
            svc["pull_policy"] = "never"
        if not svc.get("image"):
            raise ComposeImportError(f"Service {name} has no image.")
        plan.images[name] = str(svc["image"])

        if "labels" in svc:
            labels = _filter_labels(svc["labels"])
            if labels:
                svc["labels"] = labels
            else:
                svc.pop("labels")

        if "env_file" in svc:
            env_files = svc.pop("env_file")
            env_files = env_files if isinstance(env_files, list) else [env_files]
            for entry in env_files:
                path = entry.get("path") if isinstance(entry, dict) else entry
                rel = _rel_within(str(path), source_dir) if str(path).startswith("/") else None
                if str(path) not in (".env", "./.env") and rel != ".env":
                    raise ComposeImportError(
                        f"Service {name} uses env_file {path!r}; only the app's .env is supported."
                    )
            merged: dict[str, Any] = dict(env)
            merged.update(_environment_dict(svc.get("environment")))
            svc["environment"] = merged
        elif "environment" in svc:
            svc["environment"] = _environment_dict(svc["environment"])

        nets = svc.get("networks")
        if isinstance(nets, dict):
            nets = {k: v for k, v in nets.items() if k not in external_networks}
        elif isinstance(nets, list):
            nets = [n for n in nets if n not in external_networks]
        if nets is not None:
            if nets:
                svc["networks"] = nets
            else:
                svc.pop("networks")
        if svc.get("network_mode"):
            plan.warnings.append(f"{name}: network_mode {svc['network_mode']!r} kept as-is")

        new_volumes: list[Any] = []
        pg_mounts = 0
        pgdata = str(_environment_dict(svc.get("environment")).get("PGDATA") or "")
        postgres = postgres or pgdata.startswith("/")
        if postgres:
            plan.postgres_services.add(name)
        if postgres and svc.get("volumes_from"):
            raise ComposeImportError(f"{name}: PostgreSQL volumes_from is not supported.")
        for entry in svc.get("volumes") or []:
            if isinstance(entry, dict):
                source = str(entry.get("source") or "")
                kind = entry.get("type", "volume")
            else:
                source = str(entry).split(":", 1)[0]
                kind = "volume" if _is_named_volume(source) else "bind"
            if isinstance(entry, dict):
                destination = str(entry.get("target") or "")
                readonly = entry.get("read_only") is True
            else:
                parts = str(entry).split(":")
                destination = parts[1] if len(parts) > 1 else parts[0]
                readonly = len(parts) > 2 and "ro" in parts[2].split(",")
            pg_path = _postgres_path(destination)
            init_config = (
                kind == "bind" and readonly
                and destination.startswith("/docker-entrypoint-initdb.d/")
                and _rel_within(
                    f"{source_dir.rstrip('/')}/{source[2:]}" if source.startswith("./") else source,
                    source_dir,
                ) is not None
            )
            if pg_path or (postgres and not init_config):
                plan.postgres_services.add(name)
                if (
                    kind != "volume" or not _is_named_volume(source) or not destination
                    or (pgdata and pgdata != destination)
                    or (isinstance(entry, dict) and (entry.get("volume") or {}).get("subpath"))
                ):
                    raise ComposeImportError(
                        f"{name}: PostgreSQL requires a named volume rooted at PGDATA; "
                        "unsupported mount layout."
                    )
                pg_mounts += 1
                plan.postgres_keys.add(_clean_volume_key(source, source_project))
            if kind == "volume" and _is_named_volume(source):
                key = _clean_volume_key(source, source_project)
                used_volume_keys.add(source)
                if isinstance(entry, dict):
                    entry = {**entry, "source": key}
                else:
                    entry = key + str(entry)[len(source):]
                new_volumes.append(entry)
                continue
            if kind == "bind":
                host = source
                if host.startswith("./"):
                    host = f"{source_dir.rstrip('/')}/{host[2:]}"
                rel = _rel_within(host, source_dir)
                if rel is None:
                    plan.warnings.append(f"{name}: bind mount {source!r} is outside the app dir; kept")
                    new_volumes.append(entry)
                    continue
                target = f"{files_dir.rstrip('/')}/{rel}"
                plan.binds.append(BindMap(name, host, rel, target))
                if isinstance(entry, dict):
                    entry = {**entry, "source": target}
                else:
                    entry = target + str(entry)[len(source):]
                new_volumes.append(entry)
                continue
            new_volumes.append(entry)
        if name in plan.postgres_services and pg_mounts != 1:
            raise ComposeImportError(f"{name}: exactly one PostgreSQL data volume is required.")
        if new_volumes:
            svc["volumes"] = new_volumes

        new_ports: list[Any] = []
        for entry in svc.get("ports") or []:
            port = _parse_port(name, entry)
            if port is None:
                new_ports.append(entry)
                continue
            if not port.host_ip or port.host_ip in ("0.0.0.0", "::", "[::]"):
                plan.warnings.append(
                    f"{name}: port {port.host_port} is published on all interfaces"
                )
            plan.ports.append(port)
            new_ports.append(_format_port(port, port.host_port + port_offset))
        if new_ports:
            svc["ports"] = new_ports

    if missing_route is not None:
        raise MissingRoutePort(
            missing_route.service, missing_route.image, postgres_stack=bool(plan.postgres_services),
        )
    for name in excluded:
        services.pop(name, None)
    plan.ports = [p for p in plan.ports if p.service not in excluded]
    plan.binds = [b for b in plan.binds if b.service not in excluded]
    for svc in services.values():
        deps = svc.get("depends_on")
        if isinstance(deps, dict):
            deps = {k: v for k, v in deps.items() if k not in excluded}
        elif isinstance(deps, list):
            deps = [d for d in deps if d not in excluded]
        if deps is not None:
            if deps:
                svc["depends_on"] = deps
            else:
                svc.pop("depends_on")

    if plan.postgres_services and set(excluded) & plan.postgres_services:
        raise ComposeImportError("PostgreSQL cannot be excluded from the trial stack.")

    # Keep importer-owned mount paths/keys intact during DNS reference rewriting.
    trial_mounts = {n: svc.get("volumes") for n, svc in services.items()} if trial and plan.postgres_services else {}
    # Old uuid-suffixed container names become service names (service DNS still works).
    if container_names:
        pattern = re.compile("|".join(re.escape(n) for n in sorted(container_names, key=len, reverse=True)))
        doc["services"] = _map_strings(services, lambda s: pattern.sub(lambda m: container_names[m.group(0)], s))
        services = doc["services"]
        for name, mounts in trial_mounts.items():
            if mounts is not None:
                services[name]["volumes"] = mounts
        for name in local_only_images:
            if name in services:
                services[name]["image"] = overrides[name]

    # Top-level volumes: only those still referenced, renamed into the target project.
    still_used = {
        _clean_volume_key(src, source_project)
        for src in used_volume_keys
    }
    referenced_now: set[str] = set()
    for svc in services.values():
        for entry in svc.get("volumes") or []:
            src = entry.get("source") if isinstance(entry, dict) else str(entry).split(":", 1)[0]
            if src in still_used:
                referenced_now.add(src)
    new_top_volumes: dict[str, Any] = {}
    for src in sorted(used_volume_keys):
        key = _clean_volume_key(src, source_project)
        if key not in referenced_now:
            continue
        spec = top_volumes.get(src) or top_volumes.get(key) or {}
        if isinstance(spec, dict) and spec.get("external"):
            raise ComposeImportError(f"Volume {src} is external; copy it by hand first.")
        source_name = (spec or {}).get("name") or f"{source_project}_{src}"
        target_name = f"{project}_{key}"
        plan.volumes.append(VolumeMap(key=key, source_name=str(source_name), target_name=target_name))
        new_top_volumes[key] = {"name": target_name}
    # Count resolved Docker names, not Compose keys: an ordinary volume helper
    # would otherwise mount live PGDATA through a differently named Compose key.
    postgres_sources = {v.source_name for v in plan.volumes if v.key in plan.postgres_keys}
    seen_postgres_sources: set[str] = set()
    for vol in plan.volumes:
        if vol.source_name in postgres_sources:
            if vol.source_name in seen_postgres_sources:
                raise ComposeImportError("A PostgreSQL data volume resolves from multiple Compose volume keys.")
            seen_postgres_sources.add(vol.source_name)
    if new_top_volumes:
        doc["volumes"] = new_top_volumes
    else:
        doc.pop("volumes", None)

    kept_networks = {k: v for k, v in top_networks.items() if k not in external_networks}
    if kept_networks:
        doc["networks"] = kept_networks
    else:
        doc.pop("networks", None)

    if trial and plan.postgres_services:
        _isolate_trial(doc, plan, original_services, source_dir)
        for src in used_volume_keys:
            spec = top_volumes.get(src) or top_volumes.get(_clean_volume_key(src, source_project)) or {}
            if set(spec) - {"name", "external", "labels"}:
                raise ComposeImportError("PostgreSQL trial does not support custom volume drivers or options.")
    plan.services = sorted(services)
    doc = _map_strings(doc, lambda s: s.replace("$", "$$"))
    return yaml.safe_dump(doc, sort_keys=False, default_flow_style=False, width=4096), plan
