"""What an app that a team installs may ask of the server.

Every team's apps share one server. A service with the Docker socket, full access or a folder of
the server can reach the other teams, so a compose file may hold only what is known to stay inside
the app. An option that isn't on the list here is refused.
"""

import posixpath
import re
from typing import Any

import yaml

# The one in C reads the whole catalog about ten times as fast.
SafeLoader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

_SERVICE_OPTIONS = frozenset(
    {
        "image", "environment", "volumes", "depends_on", "healthcheck", "command", "ports", "restart",
        "entrypoint", "expose", "labels", "networks", "user", "platform", "container_name", "hostname",
        "ulimits", "logging", "working_dir", "init", "tmpfs", "stop_grace_period", "stop_signal",
        "shm_size", "mem_limit", "mem_reservation", "cpus", "pids_limit", "tty", "stdin_open", "deploy",
        "extra_hosts", "dns", "read_only", "cap_drop", "cap_add", "security_opt", "privileged",
        "network_mode", "volumes_from", "exclude_from_hc", "pull_policy",
    }
)  # fmt: skip
# Compose fills in a variable after the file was looked at. In these it changes nothing about what
# the app reaches.
_WITH_VARIABLES = frozenset(
    {
        "image", "environment", "command", "entrypoint", "healthcheck", "ports", "expose", "user",
        "restart", "cpus", "mem_limit", "pids_limit", "shm_size",
    }
)  # fmt: skip
_MOUNT_OPTIONS = frozenset({"type", "source", "target", "read_only", "volume", "tmpfs", "is_directory"})
# The server's own daemon writes the log, and others than these connect to addresses or read files.
_LOG_DRIVERS = frozenset({"json-file", "local", "none"})
_LOG_OPTIONS = frozenset({"max-size", "max-file", "compress"})
_DEPLOY_OPTIONS = frozenset(
    {"mode", "replicas", "resources", "restart_policy", "update_config", "rollback_config"}
)
_RESOURCES = frozenset({"cpus", "memory", "pids"})
# The largest template has fewer than a thousand.
_LARGEST = 20_000
# Lists and mappings inside each other. How many Python itself takes depends on its version.
_DEEPEST = 40
_TOP_OPTIONS = frozenset({"services", "volumes", "networks", "version", "name"})
# Docker gives most of these by itself. None of them reaches outside the container.
_CAPABILITIES = frozenset(
    {
        "AUDIT_WRITE", "CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "IPC_LOCK", "KILL", "MKNOD",
        "NET_BIND_SERVICE", "NET_RAW", "SETFCAP", "SETGID", "SETPCAP", "SETUID", "SYS_CHROOT",
        "SYS_NICE", "SYS_PTRACE",
    }
)  # fmt: skip
_HARMLESS_FILES = frozenset({"/etc/localtime", "/etc/timezone", "/dev/urandom"})
_VOLUME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*")
_WITH_DEFAULT = re.compile(r"\$\{\w+:?-([^{}]*)\}")


# What can't be read as YAML. A date that doesn't exist is a ValueError.
UNREADABLE = (yaml.YAMLError, ValueError, RecursionError)


def _is_plain(doc: Any) -> bool:
    """Only text, numbers, lists and mappings, and not endless. Compose makes text of what YAML calls
    binary, and a few lines that repeat each other can stand for millions."""
    left, seen = [(doc, 0)], 0
    while left:
        item, depth = left.pop()
        seen += 1
        if seen + len(left) > _LARGEST or depth > _DEEPEST:
            return False
        if isinstance(item, dict):
            if not all(isinstance(key, (str, int, float)) for key in item):
                return False
            left.extend((value, depth + 1) for value in item.values())
        elif isinstance(item, list):
            left.extend((value, depth + 1) for value in item)
        elif item is not None and not isinstance(item, (str, int, float)):
            return False
    return True


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [] if value is None else [value]


def _has_variable(value: Any) -> bool:
    """Whether Compose would fill something in here. It makes a plain dollar sign of two."""
    if isinstance(value, dict):
        return any(_has_variable(key) or _has_variable(item) for key, item in value.items())
    if isinstance(value, list):
        return any(_has_variable(item) for item in value)
    return "$" in str(value).replace("$$", "")


def _filled(value: Any) -> str:
    """With the default of each variable, which is what Compose uses when nobody sets it."""
    return _WITH_DEFAULT.sub(r"\1", str(value))


def _refuse_mount(volume: Any) -> str | None:
    if isinstance(volume, dict):
        if unknown := sorted(str(option) for option in volume if option not in _MOUNT_OPTIONS):
            return f"it mounts a folder with options that aren't allowed here ({', '.join(unknown)})"
        read_only = volume.get("read_only") is True
        source, kind = _filled(volume.get("source") or ""), str(volume.get("type") or "volume")
    else:
        source, separator, rest = _filled(volume).partition(":")
        if not separator:
            return None  # Only a place inside the container.
        read_only = "ro" in rest.partition(":")[2].split(",")
        # Compose takes one letter for a drive of Windows, and what follows for a folder.
        kind = "bind" if len(source) == 1 else "volume"
    if "docker.sock" in source or "podman.sock" in source:
        return "it asks for control over Docker, and with it over every app on the server"
    if not source and kind in ("volume", "tmpfs"):
        return None
    if kind == "volume" and _VOLUME.fullmatch(source):
        return None
    if posixpath.normpath(source) in _HARMLESS_FILES and read_only:
        return None
    return f"it asks for a folder of the server ({source})"


def _refuse_logging(logging: Any) -> str | None:
    if not isinstance(logging, dict) or not isinstance(logging.get("options") or {}, dict):
        return "the way it writes its log can't be read"
    driver = logging.get("driver") or "json-file"
    if driver not in _LOG_DRIVERS or set(logging) - {"driver", "options"}:
        return f"it sends its log in a way that isn't allowed here ({driver})"
    if unknown := sorted(str(o) for o in logging.get("options") or {} if o not in _LOG_OPTIONS):
        return f"it sets options of its log that aren't allowed here ({', '.join(unknown)})"
    return None


def _refuse_deploy(deploy: Any) -> str | None:
    if not isinstance(deploy, dict) or not isinstance(deploy.get("resources") or {}, dict):
        return "its deploy options can't be read"
    unknown = {option for option in deploy if option not in _DEPLOY_OPTIONS}
    for kind, resources in (deploy.get("resources") or {}).items():
        if kind not in ("limits", "reservations") or not isinstance(resources or {}, dict):
            unknown.add(kind)
        else:
            unknown |= {option for option in resources or {} if option not in _RESOURCES}
    if unknown:
        return f"it uses deploy options that aren't allowed here ({', '.join(sorted(map(str, unknown)))})"
    return None


def _refuse_service(service: dict[str, Any], names: set[str]) -> str | None:
    """``names`` are the services of the same file."""
    if unknown := sorted(str(option) for option in service if option not in _SERVICE_OPTIONS):
        return f"it uses options that aren't allowed here ({', '.join(unknown)})"
    if service.get("privileged") not in (None, False):
        return "it asks for full access to the server"
    if mode := str(service.get("network_mode") or ""):
        if mode not in ("none", "bridge", *(f"service:{name}" for name in names)):
            return "it asks for the server's own network"
    for name in _list(service.get("volumes_from")):
        if str(name).startswith("container:") or re.sub(r":r[ow]$", "", str(name)) not in names:
            return "it uses volumes_from of another app"
    if not isinstance(service.get("volumes") or [], list):
        return "its volumes can't be read"
    for volume in service.get("volumes") or []:
        if isinstance(volume, dict) and "content" in volume:
            return "it brings a file of its own, which the panel can't place yet"
        if reason := _refuse_mount(volume):
            return reason
    for name in _list(service.get("cap_add")):
        capability = str(name).upper().removeprefix("CAP_")
        if capability not in _CAPABILITIES:
            return f"it asks for a right over the server ({capability})"
    for option in _list(service.get("security_opt")):
        if str(option).replace("=", ":") not in ("no-new-privileges", "no-new-privileges:true"):
            return f"it switches off a protection of the server ({option})"
    # The router reads its addresses from these.
    labels = service.get("labels") or []
    if not isinstance(labels, (dict, list)):
        return "its labels can't be read"
    for label in labels:
        if str(label).strip().lower().startswith("tetra"):
            return "it sets an address in the router by itself"
    if service.get("logging") is not None and (reason := _refuse_logging(service["logging"])):
        return reason
    if service.get("deploy") is not None and (reason := _refuse_deploy(service["deploy"])):
        return reason
    for option, value in service.items():
        if option not in _WITH_VARIABLES and _has_variable(value):
            return f"it uses a variable where none is allowed ({option})"
    return None


def _refuse_shared(kind: str, items: Any) -> str | None:
    """A volume or network with a name of its own can be somebody else's."""
    for name, options in (items or {}).items():
        # That of the app "x" would be the main network of an app that is called "x_name".
        if kind == "network" and str(name).endswith("_default"):
            return f"its network {name} could be another app's"
        if options:
            return f"it sets options of the {kind} {name}, which could be another app's"
    return None


def volume_names(project: str, compose_yaml: str) -> list[str]:
    """What Docker calls the volumes of a stack that ``why_refused`` lets through."""
    volumes = (yaml.load(compose_yaml, Loader=SafeLoader) or {}).get("volumes")  # noqa: S506
    return [f"{project}_{key}" for key in volumes or {}]


def why_refused(compose_yaml: str) -> str | None:
    """Why an app may not run, or None. Ask with what ``normalize_compose_for_engine`` returns,
    before the panel adds its own networks and labels."""
    try:
        doc = yaml.load(compose_yaml, Loader=SafeLoader)  # noqa: S506
    except UNREADABLE:
        return "its compose file can't be read"
    if not _is_plain(doc):
        return "its compose file can't be read"
    services = doc.get("services") if isinstance(doc, dict) else None
    if not isinstance(services, dict) or not services:
        return "its compose file has no services"
    if unknown := sorted(str(o) for o in doc if o not in _TOP_OPTIONS and not str(o).startswith("x-")):
        return f"it uses options that aren't allowed here ({', '.join(unknown)})"
    for kind in ("volumes", "networks"):
        items = doc.get(kind)
        if items is not None and not isinstance(items, dict):
            return "its compose file can't be read"
        if _has_variable(list(items or {})):
            return f"it uses a variable where none is allowed ({kind})"
        if reason := _refuse_shared(kind.removesuffix("s"), items):
            return reason
    if _has_variable(list(services)):
        return "it uses a variable where none is allowed (services)"
    for service in services.values():
        if not isinstance(service, dict):
            return "its compose file can't be read"
        if reason := _refuse_service(service, {str(name) for name in services}):
            return reason
    return None
