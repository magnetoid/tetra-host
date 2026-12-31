"""What the page of one app in the marketplace says: its parts, the memory they may take and the ports they open."""

import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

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
    """The version in an image's name. Empty when it's whatever is newest."""
    tag = _filled_in(image).split("@", 1)[0].rsplit("/", 1)[-1].partition(":")[2]
    return "" if tag == "latest" else tag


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
    parts = urlsplit(link)
    if parts.scheme not in ("https", "http"):
        return ""
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.startswith("utm_")])
    return parts._replace(query=query).geturl()


def page_of(app: ShelfApp, *, mem_mb: int) -> MarketplaceApp:
    """``mem_mb`` is what the team's plan gives an app. Each part that stays up may take as much."""
    templates = {template.slug: template for template in load_catalog()}
    kinds = []
    for kind in app.kinds:
        compose = templates[kind.slug].decoded_compose()
        services = yaml.safe_load(compose)["services"]
        kinds.append(
            MarketplaceKind(
                **kind.model_dump(),
                parts=[_part_of(app, name, service.get("image")) for name, service in services.items()],
                memory_mb=mem_mb * len(services_that_stay_up(compose)),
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
