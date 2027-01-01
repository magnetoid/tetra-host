"""Counting what the router served. Every minute the panel reads what is new in the router's log.

All requests go into sums per hour. A page that a person opened is also kept by itself, for
visitors, visits and top pages. The visitor's address and browser are only read here, never kept.
What was read and how far are saved together, so nothing counts twice or is skipped.
"""

import hashlib
import logging
import secrets
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network
from time import time
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AnalyticsSecret,
    AnalyticsSite,
    AnalyticsSum,
    AppRequests,
    Domain,
    PageView,
    RouterLogPlace,
)
from app.models.domain import DOMAIN_VERIFIED
from app.modules.analytics.reading import Hit, read_line
from app.modules.domains.verified import verified_hostnames
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.edge import app_hostname, edge_enabled
from app.services.engine_apps import EngineAppNotFound, resolve_engine_app
from app.services.plugin_settings import plugin_settings
from app.services.plugin_state import PluginStateService
from app.services.stack_names import stack_owner

logger = logging.getLogger("tetra.analytics")

HOUR = 3600
DAY = 86_400
# Pages of one site that are kept by themselves in a day, so that nobody can fill the disk.
PER_DAY = 200_000
# Names of robots, or of addresses that failed, that one site can get in an hour. The rest is one together.
NAMES_AN_HOUR = 1000
OTHER = "Other"
# An answer counts in the first it took less milliseconds than, or in ms_more.
STEPS = (100, 300, 1000, 3000)


@dataclass
class _Sums:
    requests: int = 0
    robots: int = 0
    failed: int = 0
    bytes: int = 0
    steps: Counter[str] = field(default_factory=Counter)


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
    # By site, kind and hour.
    names: dict[tuple[str, str, int], Counter[str]] = field(default_factory=lambda: defaultdict(Counter))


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
        if hit.milliseconds is not None:
            sums.steps[_step(hit.milliseconds)] += 1
        if hit.robot:
            counted.names[app.site_id, "robot", hit.at // HOUR][hit.robot_name] += 1
        elif hit.status >= 400:
            counted.names[app.site_id, "failed", hit.at // HOUR][f"{hit.status} {hit.path}"] += 1
        if hit.page and not _is_from(hit.address, app.own):
            day = datetime.fromtimestamp(hit.at, UTC).date().isoformat()
            known_by = "|".join((await _secret_of(session, day), app.site_id, hit.address, hit.agent))
            counted.views[app.site_id].append({
                "site_id": app.site_id, "at": hit.at, "path": hit.path,
                "referrer": "" if hit.came_from in app.hosts else hit.came_from.removeprefix("www."),
                "visitor": hashlib.sha256(known_by.encode("utf-8", "replace")).hexdigest()[:32],
                "country": hit.country, "device": hit.device,
            })
    for (site_id, hour), sums in counted.sums.items():
        row = await session.get(AppRequests, (site_id, hour))
        if row is None:
            row = AppRequests(site_id=site_id, hour=hour, requests=0, robots=0, failed=0, bytes=0)
            for step in _STEP_NAMES:
                setattr(row, step, 0)
            session.add(row)
        row.requests += sums.requests
        row.robots += sums.robots
        row.failed += sums.failed
        row.bytes += sums.bytes
        for step, count in sums.steps.items():
            setattr(row, step, getattr(row, step) + count)
    for (site_id, kind, hour), names in counted.names.items():
        await _save_names(session, site_id, kind, hour, names)
    for site_id, views in counted.views.items():
        today = await session.scalar(
            select(func.count()).select_from(PageView).where(
                PageView.site_id == site_id, PageView.at >= int(time()) // DAY * DAY
            )
        )
        if room := views[: max(0, PER_DAY - (today or 0))]:
            await session.execute(insert(PageView), room)


async def _save_names(session: AsyncSession, site_id: str, kind: str, hour: int, names: Counter[str]) -> None:
    there = {
        row.name: row
        for row in await session.scalars(select(AnalyticsSum).where(
            AnalyticsSum.site_id == site_id, AnalyticsSum.kind == kind, AnalyticsSum.hour == hour
        ))
    }
    room = NAMES_AN_HOUR - len(there.keys() - {OTHER})
    for name, count in names.most_common():
        if name not in there and name != OTHER and room <= 0:
            name = OTHER
        if row := there.get(name):
            row.count += count
        else:
            there[name] = AnalyticsSum(site_id=site_id, kind=kind, hour=hour, name=name, count=count)
            session.add(there[name])
            room -= name != OTHER


_STEP_NAMES = (*(f"ms_{step}" for step in STEPS), "ms_more")


def _step(milliseconds: int) -> str:
    return next((f"ms_{step}" for step in STEPS if milliseconds < step), "ms_more")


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
