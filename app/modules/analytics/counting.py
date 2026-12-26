"""Counting what the router served. Every minute the panel reads what is new in the router's log.

All requests go into sums per hour. A page that a person opened is also kept by itself, for
visitors, visits and top pages. The visitor's address and browser are only read here, never kept.
What was read and how far are saved together, so nothing counts twice or is skipped.
"""

import hashlib
import json
import logging
import re
import secrets
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network
from time import time
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AnalyticsSecret,
    AnalyticsSite,
    AppRequests,
    Domain,
    PageView,
    RemovedTraffic,
    RouterLogPlace,
)
from app.models.domain import DOMAIN_VERIFIED
from app.modules.domains.verified import verified_hostnames
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.edge import app_hostname, edge_enabled
from app.services.engine_apps import EngineAppNotFound, resolve_engine_app
from app.services.plugin_settings import plugin_settings
from app.services.plugin_state import PluginStateService
from app.services.stack_names import stack_owner

logger = logging.getLogger("tetra.analytics")

KEEP_DAYS = 90
HOUR = 3600
DAY = 86_400
# Pages of one site that are kept by themselves in a day, so that nobody can fill the disk.
PER_DAY = 200_000
_ROBOT = re.compile(
    r"bot|crawl|spider|slurp|headless|lighthouse|preview|monitor|curl|wget|python|java/|go-http|axios|node",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Hit:
    """One request that the router answered."""

    at: int
    host: str
    path: str
    status: int
    size: int
    robot: bool
    # A page that a person opened, and not a picture, a script or a part of a page.
    page: bool
    came_from: str
    address: str
    agent: str


@dataclass
class _Sums:
    requests: int = 0
    robots: int = 0
    failed: int = 0
    bytes: int = 0


@dataclass(frozen=True)
class _App:
    site_id: str
    hosts: frozenset[str]
    # Whose visits the team doesn't want to see.
    own: tuple[IPv4Network | IPv6Network, ...] = ()


@dataclass
class _Counted:
    sums: dict[tuple[str, int], _Sums] = field(default_factory=lambda: defaultdict(_Sums))
    views: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))


def read_line(text: str) -> Hit | None:
    """A line of the router's log. None when it isn't about a request."""
    try:
        said = json.loads(text)
        if not str(said["logger"]).startswith("http.log.access"):
            return None
        request = said["request"]
        headers = {k.lower(): str(v[0]) for k, v in (request.get("headers") or {}).items() if v}
        answered = {k.lower(): str(v[0]) for k, v in (said.get("resp_headers") or {}).items() if v}
        status, method = int(said["status"]), str(request["method"])
        agent = headers.get("user-agent", "")
        robot = not agent or bool(_ROBOT.search(agent))
        return Hit(
            at=int(said["ts"]), host=_host(str(request["host"])), path=_path(str(request["uri"])),
            status=status, size=int(said.get("size") or 0), robot=robot,
            page=method == "GET" and not robot and _is_page(status, headers, answered),
            came_from=_website(headers.get("referer", "")),
            address=_address(headers, str(request.get("remote_ip") or "")), agent=agent,
        )
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        return None


def _is_page(status: int, headers: dict[str, str], answered: dict[str, str]) -> bool:
    if "1" in (headers.get("dnt"), headers.get("sec-gpc")):
        return False
    if "prefetch" in headers.get("sec-purpose", "") + headers.get("purpose", ""):
        return False
    if headers.get("sec-fetch-dest", "document") != "document":
        return False
    if status == 304:
        # The browser had the page already. The answer doesn't say what it was.
        return "text/html" in headers.get("accept", "")
    return status == 200 and answered.get("content-type", "").startswith("text/html")


def _address(headers: dict[str, str], nearest: str) -> str:
    """Cloudflare says whose request it passes on. Else it is the last that the web server before
    the router added; what is in front of that anybody can write."""
    if known := headers.get("cf-connecting-ip"):
        return known
    return headers.get("x-forwarded-for", "").split(",")[-1].strip() or nearest


def _host(host: str) -> str:
    return re.sub(r":\d+$", "", host.lower())


def _path(uri: str) -> str:
    # What follows ? or # can hold names and keys. A database refuses some of the unprintable.
    path = "".join(c for c in re.split(r"[?#]", uri, maxsplit=1)[0] if c.isprintable())[:500]
    return path if path.startswith("/") else "/"


def _website(referer: str) -> str:
    try:
        website = urlsplit(referer).hostname or ""
    except ValueError:
        return ""
    return "".join(c for c in website if c.isprintable())[:255]


async def count_new(engine: DockerEngine | None = None) -> int:
    """Count what the router served since the last time. How many requests that was."""
    if not edge_enabled():
        return 0
    settings = get_settings()
    engine = engine or DockerEngine(docker_bin=settings.docker_bin)
    async with session_scope() as session:
        place = await session.get(RouterLogPlace, 1)
        read_to = place.read_to if place else ""
    try:
        text = await engine.container_log(settings.edge_container, since=read_to)
    except DockerEngineError as exc:
        logger.debug("the router's log can't be read: %s", exc)
        return 0
    hits, last = [], read_to
    for line in text.splitlines():
        # Docker puts the time in front, always equally long, so later is greater.
        at, _, rest = line.partition(" ")
        if at <= read_to or not at.endswith("Z"):
            continue
        last = max(last, at)
        if hit := read_line(rest):
            hits.append(hit)
    if last == read_to:
        return 0
    async with session_scope() as session:
        await _save(session, hits)
        place = await session.get(RouterLogPlace, 1)
        if place is None:
            session.add(RouterLogPlace(id=1, read_to=last))
        else:
            place.read_to = last
    return len(hits)


async def _save(session: AsyncSession, hits: Iterable[Hit]) -> None:
    apps: dict[str, _App | None] = {}
    counted = _Counted()
    for hit in hits:
        if hit.host not in apps:
            apps[hit.host] = await _app_at(session, hit.host)
        app = apps[hit.host]
        if app is None:
            continue
        sums = counted.sums[app.site_id, hit.at // HOUR]
        sums.requests += 1
        sums.robots += hit.robot
        sums.failed += hit.status >= 500
        sums.bytes += hit.size
        if hit.page and not _is_from(hit.address, app.own):
            day = datetime.fromtimestamp(hit.at, UTC).date().isoformat()
            known_by = "|".join((await _secret_of(session, day), app.site_id, hit.address, hit.agent))
            counted.views[app.site_id].append({
                "site_id": app.site_id, "at": hit.at, "path": hit.path,
                "referrer": "" if hit.came_from in app.hosts else hit.came_from.removeprefix("www."),
                "visitor": hashlib.sha256(known_by.encode("utf-8", "replace")).hexdigest()[:32],
            })
    for (site_id, hour), sums in counted.sums.items():
        row = await session.get(AppRequests, (site_id, hour))
        if row is None:
            row = AppRequests(site_id=site_id, hour=hour, requests=0, robots=0, failed=0, bytes=0)
            session.add(row)
        row.requests += sums.requests
        row.robots += sums.robots
        row.failed += sums.failed
        row.bytes += sums.bytes
    for site_id, views in counted.views.items():
        today = await session.scalar(
            select(func.count()).select_from(PageView).where(
                PageView.site_id == site_id, PageView.at >= int(time()) // DAY * DAY
            )
        )
        if room := views[: max(0, PER_DAY - (today or 0))]:
            await session.execute(insert(PageView), room)


async def _app_at(session: AsyncSession, host: str) -> _App | None:
    """The app that opens at an address. None when there is none, or its team has analytics off."""
    own = (
        await session.execute(
            select(Domain.tenant_id, Domain.project).where(
                Domain.hostname == host, Domain.status == DOMAIN_VERIFIED
            )
        )
    ).first()
    if own:
        tenant_id, project = own
    else:
        project = host.removesuffix(f".{get_settings().apps_base_domain}")
        if project == host or (tenant_id := await stack_owner(session, project)) is None:
            return None
    try:
        app = await resolve_engine_app(session, tenant_id, project)
    except EngineAppNotFound:
        return None
    if not await PluginStateService(session, get_settings()).is_on("analytics", app.tenant_id):
        return None
    hosts = {app_hostname(project), app.domain.lower(), *await verified_hostnames(session, app.tenant_id, project)}
    chosen = await plugin_settings(session, "analytics", app.tenant_id)
    own = tuple(ip_network(a) for a in chosen["own_addresses"].split(", ") if a)
    return _App(await site_of(session, app.tenant_id, project), frozenset(hosts), own)


def _is_from(address: str, own: tuple[IPv4Network | IPv6Network, ...]) -> bool:
    try:
        return bool(own) and any(ip_address(address) in network for network in own)
    except ValueError:
        return False


async def site_of(session: AsyncSession, tenant_id: str, project: str) -> str:
    """What the app's numbers are kept under. Made when they are first needed."""
    wanted = select(AnalyticsSite.id).where(
        AnalyticsSite.tenant_id == tenant_id, AnalyticsSite.project == project
    )
    if known := await session.scalar(wanted):
        return known
    site = AnalyticsSite(tenant_id=tenant_id, project=project)
    try:
        async with session.begin_nested():
            session.add(site)
    except IntegrityError:
        # Somebody else made it at the same moment.
        return (await session.scalars(wanted)).one()
    return site.id


async def _secret_of(session: AsyncSession, day: str) -> str:
    """Mixed into what a visitor is known by. Yesterday's is overwritten, so nobody can find out
    later who a visitor was. Requests from just before midnight get the new one."""
    row = await session.get(AnalyticsSecret, 1)
    if row is None:
        row = AnalyticsSecret(id=1, day="", secret="")
        session.add(row)
    if row.day < day:
        row.day, row.secret = day, secrets.token_hex(32)
    return row.secret


async def delete_old_views() -> int:
    """What is older than the longest period that can be shown, or than a team wants to keep."""
    now = int(time())
    async with session_scope() as session:
        before = now - KEEP_DAYS * DAY
        await session.execute(delete(AppRequests).where(AppRequests.hour < before // HOUR))
        await session.execute(delete(RemovedTraffic).where(RemovedTraffic.hour < before // HOUR))
        gone = (await session.execute(delete(PageView).where(PageView.at < before))).rowcount
        teams = await session.scalars(
            select(AnalyticsSite.tenant_id).union(select(RemovedTraffic.tenant_id))
        )
        for tenant_id in teams.all():
            chosen = await plugin_settings(session, "analytics", tenant_id)
            if int(chosen["keep_days"]) >= KEEP_DAYS:
                continue
            before = now - int(chosen["keep_days"]) * DAY
            sites = select(AnalyticsSite.id).where(AnalyticsSite.tenant_id == tenant_id)
            await session.execute(
                delete(AppRequests).where(AppRequests.site_id.in_(sites), AppRequests.hour < before // HOUR)
            )
            await session.execute(
                delete(RemovedTraffic).where(
                    RemovedTraffic.tenant_id == tenant_id, RemovedTraffic.hour < before // HOUR
                )
            )
            views = await session.execute(
                delete(PageView).where(PageView.site_id.in_(sites), PageView.at < before)
            )
            gone += views.rowcount
    return gone
