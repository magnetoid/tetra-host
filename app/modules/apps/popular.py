"""What is popular on GitHub among the apps that people host themselves: counted once a day, without a key.

GitHub has no interface for its own "Trending" page. So today's list is made of two counts: who has the most stars more
than a day ago.
"""

import asyncio
import json
import logging
import re
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import PopularRepo
from app.modules.apps.schemas import PopularApp, PopularApps
from app.services.http import ProviderAPIError, request_json
from app.services.plugin_state import PLATFORM, PluginStateService
from app.services.refusals import Refused
from app.services.shelf import ShelfApp, shelf
from app.times import aware

_SEARCH = "https://api.github.com/search/repositories"
_PAGE = 100
# GitHub answers ten searches a minute without a key.
PAUSE = 7.0

_WRITTEN = json.loads((Path(__file__).resolve().parents[2] / "catalog" / "popular.json").read_text(encoding="utf-8"))
_LEFT_OUT = {repo.lower() for repo in _WRITTEN["left_out"]}
# Pages of a hundred to read for each topic, the most starred first.
_PAGES = (3, 2)

REPO = re.compile(r"[A-Za-z0-9-]{1,39}/(?!\.{1,2}$)[A-Za-z0-9._-]{1,100}")
logger = logging.getLogger("tetra.popular")

_LIST_TOPICS = {"awesome", "awesome-list", "awesome-lists"}

_A_DAY = timedelta(days=1)
# It is asked for once an hour, and a minute earlier than yesterday is a day too.
_DUE_AFTER = _A_DAY - timedelta(minutes=30)
# Newer ones get stars too often from people who don't exist.
_YOUNGEST = timedelta(days=30)
# One that an answer of GitHub left out stays in the list this long.
_KEPT = timedelta(days=3)

TOP = 100
TODAY = 25


async def _search(http: httpx.AsyncClient, query: str, page: int) -> list[dict[str, Any]]:
    for _ in range(2):
        answer = await request_json(
            http, service="GitHub", method="GET", url=_SEARCH, timeout=30,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "stars-of-the-day"},
            params={"q": query, "sort": "stars", "order": "desc", "per_page": _PAGE, "page": page},
        )
        items = answer.get("items") if isinstance(answer, dict) else None
        if not isinstance(items, list):
            raise ProviderAPIError(service="GitHub", message="GitHub returned something else than a list.")
        if not answer.get("incomplete_results"):
            return items
        await asyncio.sleep(PAUSE)
    # Half a list would look as if the others had lost their place.
    raise ProviderAPIError(service="GitHub", message="GitHub didn't finish its search.")


def _searches(ours: list[str], now: datetime) -> Iterable[tuple[str, int]]:
    for topic, pages in zip(_WRITTEN["topics"], _PAGES, strict=True):
        for page in range(1, pages + 1):
            yield f"topic:{topic}", page
    # Those on their way up, which may not be among the most starred yet.
    yield f"topic:{_WRITTEN['topics'][0]} created:>{(now - timedelta(days=365)):%Y-%m-%d}", 1
    for start in range(0, len(ours), _PAGE):
        yield " ".join(f"repo:{repo}" for repo in ours[start : start + _PAGE]), 1


def _is_an_app(item: dict[str, Any], now: datetime) -> bool:
    repo = item["full_name"].lower()
    return not (
        repo in _LEFT_OUT
        or repo.split("/")[1].startswith("awesome")
        or _LIST_TOPICS & set(item.get("topics") or [])
        or item.get("archived")
        or datetime.fromisoformat(item["created_at"]) > now - _YOUNGEST
    )


async def _ask(http: httpx.AsyncClient, now: datetime) -> tuple[dict[int, dict[str, Any]], set[int]]:
    """What GitHub has today by its number there, and the numbers of those that stay out."""
    ours = {app.repo.lower(): app.repo for app in await asyncio.to_thread(shelf) if app.repo}
    found: dict[int, dict[str, Any]] = {}
    out: set[int] = set()
    for turn, (query, page) in enumerate(_searches(list(ours.values()), now)):
        if turn:
            await asyncio.sleep(PAUSE)
        for item in await _search(http, query, page):
            repo = str(item["full_name"])
            if REPO.fullmatch(repo) and (repo.lower() in ours or _is_an_app(item, now)):
                found[int(item["id"])] = item
            else:
                out.add(int(item["id"]))
    if not found:
        raise ProviderAPIError(service="GitHub", message="GitHub found nothing at all.")
    if lost := ours.keys() - {item["full_name"].lower() for item in found.values()}:
        # Most likely they have another name now, which shelf.json should say.
        logger.info("not on GitHub under the name in shelf.json: %s", ", ".join(sorted(ours[name] for name in lost)))
    return found, out


def _in_a_day(before: PopularRepo, stars: int, now: datetime) -> int | None:
    passed = now - aware(before.counted_at)
    if not timedelta() < passed <= _KEPT:
        return None
    return round((stars - before.stars) * (_A_DAY / passed))


async def count_when_due(http: httpx.AsyncClient, now: datetime) -> bool:
    """Counts, unless it was done in the last day. Whether it did."""
    async with session_scope() as session:
        if not await PluginStateService(session, get_settings()).is_on("templates", PLATFORM):
            return False
        last = await session.scalar(select(func.max(PopularRepo.counted_at)))
    if last is not None and now - aware(last) < _DUE_AFTER:
        return False
    found, out = await _ask(http, now)  # No session is open meanwhile: SQLite has one writer.
    async with session_scope() as session:
        known = {row.id: row for row in await session.scalars(select(PopularRepo))}
        for key, item in found.items():
            stars = int(item["stargazers_count"])
            row = known.get(key)
            if row is None:
                session.add(row := PopularRepo(id=key, gained=None))
            else:
                row.gained = _in_a_day(row, stars, now)
            row.repo, row.stars, row.counted_at = item["full_name"], stars, now
            row.description = str(item.get("description") or "")[:300]
        await session.flush()
        gone = [key for key, row in known.items() if key in out or aware(row.counted_at) < now - _KEPT]
        await session.execute(
            delete(PopularRepo)
            .where(PopularRepo.id.in_(gone), PopularRepo.hidden.is_(False))
            .execution_options(synchronize_session=False)
        )
    return True


def _shown(row: PopularRepo, ours: dict[str, ShelfApp], latest: datetime) -> PopularApp:
    app = ours.get(row.repo.lower())
    return PopularApp(
        repo=row.repo, name=app.name if app else row.repo.split("/")[1], description=row.description, stars=row.stars,
        gained=row.gained if row.counted_at == latest else None,
        app=app.id if app else None, category=app.category if app else "", logo=app.logo if app else "",
    )


async def lists(session: AsyncSession, *, with_hidden: bool) -> PopularApps:
    rows = list(await session.scalars(select(PopularRepo).order_by(PopularRepo.stars.desc(), PopularRepo.id)))
    if not rows:
        return PopularApps()
    ours = {app.repo.lower(): app for app in await asyncio.to_thread(shelf) if app.repo}
    latest = max(row.counted_at for row in rows)
    apps = [_shown(row, ours, latest) for row in rows if not row.hidden and row.counted_at >= latest - _KEPT]
    return PopularApps(
        counted_at=aware(latest),
        top=apps[:TOP],
        today=sorted((app for app in apps if (app.gained or 0) > 0), key=lambda app: -(app.gained or 0))[:TODAY],
        hidden=[row.repo for row in rows if row.hidden] if with_hidden else [],
    )


async def hide(session: AsyncSession, repo: str, hidden: bool) -> str | None:
    """The project's name, or None when it was so already."""
    row = await session.scalar(
        select(PopularRepo).where(func.lower(PopularRepo.repo) == repo.lower()).order_by(PopularRepo.counted_at.desc()).limit(1)
    )
    if row is None:
        raise Refused("This project isn't in the list.", 404)
    changed = await session.execute(
        update(PopularRepo)
        .where(PopularRepo.id == row.id, PopularRepo.hidden.is_(not hidden))
        .values(hidden=hidden)
    )
    return row.repo if changed.rowcount else None
