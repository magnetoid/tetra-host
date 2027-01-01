"""Once a night: finished days become sums, and what is too old goes.

Single page views stay for 90 days at most, their sums for a year. A visitor is known for one day,
so the visitors of many days are those of each day added up.
"""

from collections import Counter, defaultdict
from time import time

from sqlalchemy import and_, delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import (
    AnalyticsDay,
    AnalyticsSite,
    AnalyticsSum,
    AppRequests,
    PageView,
    RemovedTraffic,
)
from app.modules.analytics.counting import DAY, HOUR, OTHER
from app.modules.analytics.service import named_by, one_if, visits_of
from app.services.plugin_settings import plugin_settings

KEEP_DAYS = 90
SUMS_DAYS = 365
# How many names of a kind stay by themselves for a site and day.
NAMES = 200
# What is counted by the hour stays that way this long.
HOURS_FOR_DAYS = 8
OF_VIEWS = ("page", "source", "country", "device")
_AT_ONCE = 100


async def add_up_days() -> int:
    """How many days of sites were added up. A day whose page views came late is added up again."""
    today = int(time()) // DAY
    async with session_scope() as session:
        day = PageView.at // DAY
        seen = (
            select(PageView.site_id, day.label("day"), func.count().label("pages"))
            .where(PageView.at < today * DAY).group_by(PageView.site_id, day).subquery()
        )
        waiting = (await session.execute(
            select(seen.c.site_id, seen.c.day)
            .outerjoin(
                AnalyticsDay, and_(AnalyticsDay.site_id == seen.c.site_id, AnalyticsDay.day == seen.c.day)
            )
            .where(func.coalesce(AnalyticsDay.pageviews, 0) != seen.c.pages)
            # So that a report has few days to read one by one when this is stopped halfway.
            .order_by(seen.c.day)
        )).all()
    for site, number in waiting:
        async with session_scope() as session:
            await _add_up(session, site, int(number))
    async with session_scope() as session:
        await _join_hours(session, (today - HOURS_FOR_DAYS) * 24)
    return len(waiting)


async def _add_up(session: AsyncSession, site: str, day: int) -> None:
    start, end = day * DAY, (day + 1) * DAY
    of_day = (PageView.site_id == site, PageView.at >= start, PageView.at < end)
    views = visits_of([site], start, end)
    pages, visits, bounces, seconds = (await session.execute(select(
        func.count(), func.sum(one_if(views.c.starts)), func.sum(one_if(views.c.starts & views.c.ends)),
        func.sum(views.c.seconds),
    ).select_from(views))).one()
    visitors = await session.scalar(select(func.count(PageView.visitor.distinct())).where(*of_day))
    counted = {
        kind: Counter(dict((await session.execute(query)).tuples().all()))
        for kind, query in named_by([site], start, end).items()
    }
    await session.execute(delete(AnalyticsDay).where(AnalyticsDay.site_id == site, AnalyticsDay.day == day))
    session.add(AnalyticsDay(
        site_id=site, day=day, pageviews=pages, visitors=visitors or 0, visits=int(visits or 0),
        bounces=int(bounces or 0), seconds=int(seconds or 0),
    ))
    for kind in OF_VIEWS:
        await _replace(session, site, day, kind, counted[kind])


async def _replace(session: AsyncSession, site: str, day: int, kind: str, names: Counter[str]) -> None:
    """The names of a whole day, at its first hour. Beyond the largest they are one together."""
    await session.execute(delete(AnalyticsSum).where(
        AnalyticsSum.site_id == site, AnalyticsSum.kind == kind,
        AnalyticsSum.hour >= day * 24, AnalyticsSum.hour < (day + 1) * 24,
    ))
    rest = names.pop(OTHER, 0)
    largest = dict(names.most_common(NAMES))
    if rest := rest + sum(names.values()) - sum(largest.values()):
        largest[OTHER] = rest
    rows = [
        {"site_id": site, "hour": day * 24, "kind": kind, "name": name, "count": count}
        for name, count in largest.items()
    ]
    for i in range(0, len(rows), _AT_ONCE):
        await session.execute(insert(AnalyticsSum), rows[i : i + _AT_ONCE])


async def _join_hours(session: AsyncSession, before: int) -> None:
    """The hours of older days become one row a name."""
    day = AnalyticsSum.hour // 24
    waiting = await session.execute(
        select(AnalyticsSum.site_id, day, AnalyticsSum.kind)
        .where(AnalyticsSum.hour < before, AnalyticsSum.hour % 24 != 0).distinct()
    )
    days: dict[tuple[str, int], list[str]] = defaultdict(list)
    for site, number, kind in waiting:
        days[site, int(number)].append(kind)
    for (site, number), kinds in days.items():
        for kind in kinds:
            rows = await session.execute(
                select(AnalyticsSum.name, func.sum(AnalyticsSum.count)).where(
                    AnalyticsSum.site_id == site, AnalyticsSum.kind == kind,
                    AnalyticsSum.hour >= number * 24, AnalyticsSum.hour < (number + 1) * 24,
                ).group_by(AnalyticsSum.name)
            )
            await _replace(session, site, number, kind, Counter({name: int(n) for name, n in rows}))


async def delete_old() -> int:
    """What is older than can be shown, or than a team wants to keep. Only whole days go: what is left
    of half a day would be added up as if it were all of it. How many page views went."""
    today = int(time()) // DAY
    async with session_scope() as session:
        gone = await _delete(session, today - KEEP_DAYS, today - SUMS_DAYS)
        teams = await session.scalars(
            select(AnalyticsSite.tenant_id).union(select(RemovedTraffic.tenant_id))
        )
        for tenant_id in teams.all():
            chosen = int((await plugin_settings(session, "analytics", tenant_id))["keep_days"])
            if chosen < SUMS_DAYS:
                gone += await _delete(session, today - min(chosen, KEEP_DAYS), today - chosen, tenant_id)
    return gone


async def _delete(session: AsyncSession, views_from: int, sums_from: int, tenant_id: str | None = None) -> int:
    """Everything before these days, of one team or of all."""
    sites = select(AnalyticsSite.id).where(AnalyticsSite.tenant_id == tenant_id)
    for table, old in (
        (AppRequests, AppRequests.hour < sums_from * DAY // HOUR),
        (AnalyticsSum, AnalyticsSum.hour < sums_from * 24),
        (AnalyticsDay, AnalyticsDay.day < sums_from),
    ):
        await session.execute(delete(table).where(old, *([table.site_id.in_(sites)] if tenant_id is not None else [])))
    removed = delete(RemovedTraffic).where(RemovedTraffic.hour < sums_from * DAY // HOUR)
    views = delete(PageView).where(PageView.at < views_from * DAY)
    if tenant_id is not None:
        removed, views = removed.where(RemovedTraffic.tenant_id == tenant_id), views.where(PageView.site_id.in_(sites))
    await session.execute(removed)
    return (await session.execute(views)).rowcount
