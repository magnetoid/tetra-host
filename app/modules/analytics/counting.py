"""Counting visitors. `/static/count.js`, one line on an app's pages, tells ``POST /api/count``
which page was opened.

Whatever comes in gets the same empty answer, so nobody learns from it what is counted. Views wait
in memory and are saved together, so that a busy site doesn't hold the panel's database. When the
panel stops, those of the last seconds are lost.
"""

import asyncio
import hashlib
import json
import logging
import re
import secrets
from collections import Counter as Tally
from dataclasses import dataclass
from datetime import UTC, datetime
from time import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from sqlalchemy import delete, insert, select
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.db import session_scope
from app.models import AnalyticsSecret, AnalyticsSite, Domain, PageView
from app.models.domain import DOMAIN_VERIFIED
from app.services.engine_apps import EngineAppNotFound, resolve_engine_app
from app.services.plugin_state import PluginStateService

logger = logging.getLogger("tetra.analytics")

ADDRESS = "/api/count"
KEEP_DAYS = 90
DAY = 86_400
# Seconds between two savings.
EVERY = 5
# From one address, for all sites together.
PER_MINUTE = 60
# What one site may add in a day, and what may wait, so that nobody can fill the disk or the memory.
PER_DAY = 200_000
MOST_WAITING = 20_000
_LARGEST = 2048
# How long an app's addresses, and that analytics is on, are believed.
_BELIEVED = 60
_ROBOT = re.compile(
    r"bot|crawl|spider|slurp|headless|lighthouse|preview|monitor|curl|wget|python|java/|go-http|axios|node",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _Site:
    """Nothing is counted for a site without ``hosts``."""

    hosts: frozenset[str]
    until: float


class Counter:
    def __init__(self) -> None:
        self._waiting: list[dict] = []
        self._saving: asyncio.Task | None = None
        self._sites: dict[str, _Site] = {}
        self._secret = ("", "")
        self._one_at_a_time = asyncio.Lock()
        self._minute = 0
        self._this_minute: Tally[str] = Tally()
        self._today = ""
        self._this_day: Tally[str] = Tally()

    async def count(self, request: Request, body: bytes) -> None:
        agent = request.headers.get("user-agent", "")
        if not agent or _ROBOT.search(agent):
            return
        if "1" in (request.headers.get("dnt"), request.headers.get("sec-gpc")):
            return
        now = time()
        address = request.client.host if request.client else ""
        if not self._within_the_minute(address, now):
            return
        said = _read(body)
        if said is None:
            return
        site_id, path, came_from = said
        site = await self._site(site_id, now)
        if (urlsplit(request.headers.get("origin", "")).hostname or "") not in site.hosts:
            return
        day = datetime.fromtimestamp(now, UTC).date().isoformat()
        if not self._within_the_day(site_id, day) or len(self._waiting) >= MOST_WAITING:
            return
        known_by = "|".join((await self._secret_of(day), site_id, address, agent))
        self._waiting.append({
            "site_id": site_id, "at": int(now), "path": path,
            "referrer": "" if came_from in site.hosts else came_from.removeprefix("www."),
            "visitor": hashlib.sha256(known_by.encode("utf-8", "replace")).hexdigest()[:32],
        })
        self._save_soon()

    def _within_the_minute(self, address: str, now: float) -> bool:
        if self._minute != (minute := int(now // 60)):
            self._minute, self._this_minute = minute, Tally()
        self._this_minute[address] += 1
        return self._this_minute[address] <= PER_MINUTE

    def _within_the_day(self, site_id: str, day: str) -> bool:
        if self._today != day:
            self._today, self._this_day = day, Tally()
        self._this_day[site_id] += 1
        return self._this_day[site_id] <= PER_DAY

    async def _site(self, site_id: str, now: float) -> _Site:
        known = self._sites.get(site_id)
        if known is None or known.until <= now:
            if len(self._sites) > 10_000:
                self._sites.clear()
            known = self._sites[site_id] = _Site(await _hosts_of(site_id), now + _BELIEVED)
        return known

    async def _secret_of(self, day: str) -> str:
        """Mixed into what a visitor is known by. Yesterday's is overwritten, so nobody can find out
        later who a visitor was."""
        async with self._one_at_a_time:
            if self._secret[0] != day:
                async with session_scope() as session:
                    row = await session.get(AnalyticsSecret, 1)
                    if row is None:
                        row = AnalyticsSecret(id=1, day="", secret="")
                        session.add(row)
                    if row.day != day:
                        row.day, row.secret = day, secrets.token_hex(32)
                    self._secret = (day, row.secret)
            return self._secret[1]

    def _save_soon(self) -> None:
        if self._saving is None or self._saving.done():
            self._saving = asyncio.create_task(self._save_in_a_moment())

    async def _save_in_a_moment(self) -> None:
        while self._waiting:
            await asyncio.sleep(EVERY)
            await self.save()

    async def save(self) -> None:
        views, self._waiting = self._waiting, []
        if not views:
            return
        try:
            async with session_scope() as session:
                await session.execute(insert(PageView), views)
        except OperationalError:
            logger.warning("%d page views couldn't be saved now, they wait", len(views))
            self._waiting = views + self._waiting
        except Exception:  # noqa: BLE001 — counting must never disturb anything else
            logger.exception("%d page views are lost", len(views))


counter = Counter()


def _read(body: bytes) -> tuple[str, str, str] | None:
    """The site's id, the page, and the website somebody came from."""
    try:
        said = json.loads(body)
        site_id, path, came_from = said["app"], said["path"], said.get("from") or ""
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    if not all(isinstance(value, str) for value in (site_id, path, came_from)):
        return None
    # What follows ? or # can hold names and keys. A database refuses some of the unprintable.
    path = "".join(c for c in re.split(r"[?#]", path, maxsplit=1)[0] if c.isprintable())[:500]
    if not path.startswith("/") or len(site_id) != 32:
        return None
    try:
        website = urlsplit(came_from).hostname or ""
    except ValueError:
        website = ""
    return site_id, path, "".join(c for c in website if c.isprintable())[:255]


async def _hosts_of(site_id: str) -> frozenset[str]:
    """The addresses the app opens at. None when there is no such app, or analytics is off."""
    async with session_scope() as session:
        site = await session.get(AnalyticsSite, site_id)
        if site is None:
            return frozenset()
        if not await PluginStateService(session, get_settings()).is_on("analytics", site.tenant_id):
            return frozenset()
        try:
            app = await resolve_engine_app(session, site.tenant_id, site.project)
        except EngineAppNotFound:
            return frozenset()
        own = await session.scalars(
            select(Domain.hostname).where(
                Domain.tenant_id == site.tenant_id, Domain.project == site.project,
                Domain.status == DOMAIN_VERIFIED,
            )
        )
        return frozenset(name.lower() for name in (app.domain, *own) if name)


async def delete_old_views() -> int:
    """What is older than the longest period that can be shown."""
    async with session_scope() as session:
        gone = await session.execute(delete(PageView).where(PageView.at < int(time()) - KEEP_DAYS * DAY))
        return gone.rowcount


router = APIRouter()


@router.post(ADDRESS, include_in_schema=False)
async def count(request: Request) -> Response:
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > _LARGEST:
            return Response(status_code=204)
    try:
        await counter.count(request, body)
    except Exception:  # noqa: BLE001 — the site's visitor can do nothing about it
        logger.exception("a page view couldn't be counted")
    return Response(status_code=204)


class _WithoutVisitors(logging.Filter):
    """The server's log names the address of whoever asks. Those of a site's visitors stay out."""

    def filter(self, record: logging.LogRecord) -> bool:
        asked = record.args[2] if isinstance(record.args, tuple) and len(record.args) > 2 else ""
        return not str(asked).startswith(ADDRESS)


def keep_visitors_out_of_the_log() -> None:
    logging.getLogger("uvicorn.access").addFilter(_WithoutVisitors())
