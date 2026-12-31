"""What the page of one app in the marketplace says: its parts, the memory they may take and the ports they open."""

import re
from typing import Any
from urllib.parse import urlsplit

import yaml

from app.modules.apps.schemas import AppPart, AppPort, MarketplaceApp, MarketplaceKind
from app.services.app_catalog import load_catalog, services_that_stay_up
from app.services.shelf import ShelfApp

# Every template of today comes from there (app/catalog/NOTICE.md).
SOURCE = "Coolify, Apache 2.0"

_DEFAULT = re.compile(r"\$\{[A-Za-z0-9_]+:?-([^}$]*)\}")
_VARIABLE = re.compile(r"\$\{[^}]*\}|\$[A-Za-z0-9_]+")

# Images whose name isn't how their makers write it.
_NAMES = {
    "clickhouse-server": "ClickHouse", "elasticsearch": "Elasticsearch", "keydb": "KeyDB", "mariadb": "MariaDB",
    "minio": "MinIO", "mongo": "MongoDB", "mysql": "MySQL", "nginx": "nginx", "pgvector": "PostgreSQL",
    "postgres": "PostgreSQL", "postgresql": "PostgreSQL", "qdrant": "Qdrant", "rabbitmq": "RabbitMQ", "redis": "Redis",
    "valkey": "Valkey",
}


def _filled_in(text: Any) -> str:
    """As Compose reads it when nobody set a variable."""
    return _VARIABLE.sub("", _DEFAULT.sub(r"\1", str(text or "")))


def version_of(image: str) -> str:
    """The version in an image's name. Empty for one that moves on, such as ``latest`` or ``alpine``."""
    tag = _filled_in(image).split("@", 1)[0].rsplit("/", 1)[-1].partition(":")[2]
    return tag if re.search(r"\d", tag) else ""


def _part_of(app: ShelfApp, service: str, image: str) -> AppPart:
    image = _filled_in(image)
    last = image.split("@", 1)[0].rsplit("/", 1)[-1].partition(":")[0] or service
    name = app.name if app.id in (last, service) else _NAMES.get(last, last)
    return AppPart(name=name, image=image, version=version_of(image))


def _number(text: Any) -> int | None:
    text = _filled_in(text).strip()
    return int(text) if text.isdecimal() else None


def ports_of(service: dict) -> list[tuple[int | None, int, str]]:
    """Port of the server, port of the app, protocol. Without a port of its own, Docker picks one."""
    found = []
    for entry in service.get("ports") or []:
        if isinstance(entry, dict):
            server, inside, protocol = entry.get("published"), entry.get("target"), entry.get("protocol")
        else:
            address, _, protocol = _filled_in(entry).partition("/")
            before, _, inside = address.rpartition(":")
            server = before.rpartition(":")[2]
        if (inside := _number(inside)) is not None:
            found.append((_number(server), inside, protocol or "tcp"))
    return found


def documentation(link: str) -> str:
    """The link without the marks that tell its site who sent the person."""
    if urlsplit(link).scheme not in ("https", "http"):
        return ""
    # Some links have them behind a second "?" or behind "#", so they aren't always part of the query.
    return re.sub(r"[?&]+(?=#|$)", "", re.sub(r"(?<=[?&])utm_[^&#]*&?", "", link))


def megabytes(limit: Any) -> int:
    """A ``mem_limit`` as Compose reads it, or 0 when there is none."""
    found = re.fullmatch(r"(\d+)([bkmg]?)b?", _filled_in(limit).strip().lower())
    return int(found[1]) * {"k": 1024, "m": 1024**2, "g": 1024**3}.get(found[2], 1) // 1024**2 if found else 0


def page_of(app: ShelfApp, *, mem_mb: int) -> MarketplaceApp:
    """``mem_mb`` is what the team's plan gives an app. Each part that stays up may take as much, or its own limit."""
    templates = {template.slug: template for template in load_catalog()}
    kinds = []
    for kind in app.kinds:
        compose = templates[kind.slug].decoded_compose()
        services = yaml.safe_load(compose)["services"]
        kinds.append(
            MarketplaceKind(
                **kind.model_dump(),
                parts=[_part_of(app, name, service.get("image")) for name, service in services.items()],
                memory_mb=sum(megabytes(services[name].get("mem_limit")) or mem_mb for name in services_that_stay_up(compose)),
                ports=[
                    AppPort(server=server, app=inside, protocol=protocol)
                    for service in services.values() for server, inside, protocol in ports_of(service)
                ],
            )
        )
    return MarketplaceApp(
        **app.model_dump(exclude={"kinds"}), kinds=kinds, source=SOURCE,
        documentation=documentation(templates[app.kinds[0].slug].documentation),
    )
