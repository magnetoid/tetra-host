"""What an app served and who visited it, from what ``counting`` keeps.

A visit is a visitor's pages with less than half an hour between them. A visitor is known for one
day only, so somebody who comes on three days counts three times.
"""

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from time import time
from typing import Any

from sqlalchemy import case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AnalyticsDay, AnalyticsSite, AnalyticsSum, AppRequests, PageView
from app.modules.analytics.counting import DAY, HOUR, OTHER, site_of
from app.services.engine_apps import resolve_engine_app

PERIOD_DAYS: dict[str, int] = {"24h": 1, "7d": 7, "30d": 30, "90d": 90, "12m": 365}
USUAL_PERIOD = "7d"
VISIT_ENDS_AFTER = 30 * 60
_TOP = 8
# SQLite takes 999 values in a question, and one names the sites up to five times.
_SITES_AT_ONCE = 150
STEP_NAMES = ("ms_100", "ms_300", "ms_1000", "ms_3000", "ms_more")
DIRECT = "(direct)"
# How a country or device that isn't known is asked for.
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Span:
    """A period as whole hours or days, the running one included."""

    period: str
    unit: int
    first: int
    count: int

    @classmethod
    def of(cls, period: str) -> "Span":
        period = period if period in PERIOD_DAYS else USUAL_PERIOD
        unit, count = (HOUR, 24) if period == "24h" else (DAY, PERIOD_DAYS[period])
        return cls(period, unit, int(time()) // unit - count + 1, count)

    def before(self) -> "Span":
        """As long, and right before it."""
        return Span(self.period, self.unit, self.first - self.count, self.count)

    @property
    def start(self) -> int:
        return self.first * self.unit

    @property
    def end(self) -> int:
        return (self.first + self.count) * self.unit

    def names(self) -> list[str]:
        form = "%Y-%m-%dT%H:00:00Z" if self.unit == HOUR else "%Y-%m-%d"
        return [
            datetime.fromtimestamp((self.first + i) * self.unit, UTC).strftime(form)
            for i in range(self.count)
        ]


@dataclass(frozen=True)
class Only:
    """Visitors who came from there, or opened that page. Everything they did that day counts."""

    page: str = ""
    source: str = ""
    country: str = ""
    device: str = ""

    def __bool__(self) -> bool:
        return any((self.page, self.source, self.country, self.device))


@dataclass
class Numbers:
    visitors: int = 0
    pageviews: int = 0
    visits: int = 0
    bounces: int = 0
    seconds: int = 0
    # All that was served: robots, pictures and scripts too.
    requests: int = 0
    robots: int = 0
    failed: int = 0
    bytes: int = 0
    steps: dict[str, int] = field(default_factory=lambda: dict.fromkeys(STEP_NAMES, 0))
    # One of each hour or day of the span.
    requests_by: list[int] = field(default_factory=list)
    failed_by: list[int] = field(default_factory=list)
    pageviews_by: list[int] = field(default_factory=list)
    visits_by: list[int] = field(default_factory=list)
    visitors_by: list[int] = field(default_factory=list)

    @classmethod
    def none(cls, span: Span) -> "Numbers":
        def empty() -> list[int]:
            return [0] * span.count

        return cls(
            requests_by=empty(), failed_by=empty(), pageviews_by=empty(), visits_by=empty(), visitors_by=empty()
        )

    def add(self, other: "Numbers") -> None:
        for each in fields(self):
            mine, theirs = getattr(self, each.name), getattr(other, each.name)
            if isinstance(mine, int):
                setattr(self, each.name, mine + theirs)
            elif isinstance(mine, dict):
                setattr(self, each.name, {k: v + theirs[k] for k, v in mine.items()})
            else:
                setattr(self, each.name, [a + b for a, b in zip(mine, theirs, strict=True)])

    @property
    def bounce_rate(self) -> int:
        return round(self.bounces / self.visits * 100) if self.visits else 0

    @property
    def average_seconds(self) -> int:
        return round(self.seconds / self.visits) if self.visits else 0


class AnalyticsService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_analytics_for_project(
        self, tenant_id: str | None, project: str, *, period: str = USUAL_PERIOD
    ) -> dict[str, Any]:
        """Raises ``EngineAppNotFound`` when the app isn't this team's."""
        app = await resolve_engine_app(self.session, tenant_id, project)
        site = await site_of(self.session, app.tenant_id, project)
        span = Span.of(period)
        seen = (await self.numbers([site], span))[site]
        named = await self.parts([site], span)
        return {
            "configured": True,
            "ready": True,
            "period": span.period,
            "counted": site in await self.counted([site]),
            "summary": {
                "requests": seen.requests,
                "robots": seen.robots,
                "failed": seen.failed,
                "bytes": seen.bytes,
                "pageviews": seen.pageviews,
                "visitors": seen.visitors,
                "visits": seen.visits,
                "bounce_rate": seen.bounce_rate,
                "avg_seconds": seen.average_seconds,
            },
            "series": [
                {"date": name, "requests": requests, "pageviews": pages, "sessions": visits}
                for name, requests, pages, visits in zip(
                    span.names(), seen.requests_by, seen.pageviews_by, seen.visits_by, strict=True
                )
            ],
            "top_pages": [{"label": name, "count": n} for name, n in largest(named["page"], _TOP)],
            "top_referrers": [{"label": name or DIRECT, "count": n} for name, n in largest(named["source"], _TOP)],
        }

    async def sites_of(self, tenant_id: str) -> dict[str, str]:
        """The ids of the team's apps that have one, by app."""
        rows = await self.session.execute(
            select(AnalyticsSite.project, AnalyticsSite.id).where(AnalyticsSite.tenant_id == tenant_id)
        )
        return dict(rows.tuples().all())

    async def counted(self, sites: list[str]) -> set[str]:
        """Those that the router ever wrote down a request for."""
        found: set[str] = set()
        for some in _some_at_once(sites):
            found |= set(await self.session.scalars(
                select(AppRequests.site_id).where(AppRequests.site_id.in_(some)).distinct()
            ))
        return found

    async def numbers(self, sites: list[str], span: Span, only: Only = Only()) -> dict[str, Numbers]:
        """Of each site. With ``only`` what was served isn't known, and is 0."""
        found = {site: Numbers.none(span) for site in sites}
        for some in _some_at_once(sites):
            if span.unit == DAY and not only:
                await self._add_finished_days(found, some, span)
            await self._add_views(found, some, span, only)
            if not only:
                await self._add_served(found, some, span)
        return found

    async def _add_finished_days(self, found: dict[str, Numbers], sites: list[str], span: Span) -> None:
        rows = await self.session.scalars(select(AnalyticsDay).where(
            AnalyticsDay.site_id.in_(sites), AnalyticsDay.day >= span.first, AnalyticsDay.day < span.first + span.count
        ))
        for row in rows:
            seen, place = found[row.site_id], row.day - span.first
            for name in ("visitors", "pageviews", "visits", "bounces", "seconds"):
                setattr(seen, name, getattr(seen, name) + getattr(row, name))
            seen.visitors_by[place] += row.visitors
            seen.pageviews_by[place] += row.pageviews
            seen.visits_by[place] += row.visits

    async def _add_views(self, found: dict[str, Numbers], sites: list[str], span: Span, only: Only) -> None:
        # Read once: working out where visits start and end is most of the work.
        start, rules = await self._where(sites, span, only)
        views = visits_of(sites, start, span.end, *rules)
        part = views.c.at // span.unit
        parts = select(
            views.c.site_id, part, func.count(), func.sum(one_if(views.c.starts)),
            func.sum(one_if(views.c.starts & views.c.ends)), func.sum(views.c.seconds),
            func.count(views.c.visitor.distinct()),
        ).group_by(views.c.site_id, part)
        for site, at, pages, visits, bounces, seconds, visitors in await self.session.execute(parts):
            seen, place = found[site], int(at) - span.first
            seen.pageviews += pages
            seen.visits += int(visits)
            seen.bounces += int(bounces)
            seen.seconds += int(seconds)
            seen.pageviews_by[place] += pages
            seen.visits_by[place] += int(visits)
            seen.visitors_by[place] += visitors
            # Nobody is known for two days, but one person comes in several hours.
            seen.visitors += visitors if span.unit == DAY else 0
        if span.unit == HOUR:
            people = select(views.c.site_id, func.count(views.c.visitor.distinct())).group_by(views.c.site_id)
            for site, visitors in await self.session.execute(people):
                found[site].visitors = visitors

    async def _add_served(self, found: dict[str, Numbers], sites: list[str], span: Span) -> None:
        part = AppRequests.hour * HOUR // span.unit
        served = (
            select(
                AppRequests.site_id, part, func.sum(AppRequests.requests), func.sum(AppRequests.robots),
                func.sum(AppRequests.failed), func.sum(AppRequests.bytes),
                *(func.sum(getattr(AppRequests, step)) for step in STEP_NAMES),
            )
            .where(
                AppRequests.site_id.in_(sites), AppRequests.hour >= span.start // HOUR,
                AppRequests.hour < span.end // HOUR,
            )
            .group_by(AppRequests.site_id, part)
        )
        for site, at, requests, robots, failed, size, *steps in await self.session.execute(served):
            seen, place = found[site], int(at) - span.first
            seen.requests += int(requests)
            seen.robots += int(robots)
            seen.failed += int(failed)
            seen.bytes += int(size)
            seen.requests_by[place] += int(requests)
            seen.failed_by[place] += int(failed)
            for name, count in zip(STEP_NAMES, steps, strict=True):
                seen.steps[name] += int(count)

    async def _where(self, sites: list[str], span: Span, only: Only) -> tuple[int, list[Any]]:
        """Since when, and which, page views no sum has: all of a narrowed answer and of single hours, else
        those since the first one in a day of its app that wasn't added up."""
        start, rules = span.start, []
        if span.unit == DAY and not only:
            rules.append(~exists().where(
                AnalyticsDay.site_id == PageView.site_id, AnalyticsDay.day == PageView.at // DAY
            ))
            first = await self.session.scalar(select(func.min(PageView.at)).where(
                PageView.site_id.in_(sites), PageView.at >= start, PageView.at < span.end, *rules
            ))
            start = span.end if first is None else first
        for column, wanted in (
            (PageView.path, only.page), (PageView.country, only.country), (PageView.device, only.device)
        ):
            if wanted:
                rules.append(PageView.visitor.in_(
                    select(PageView.visitor).where(
                        PageView.site_id.in_(sites), PageView.at >= start, PageView.at < span.end,
                        column == ("" if wanted == UNKNOWN else wanted),
                    )
                ))
        if only.source:
            # Only its first page says where a visit came from.
            visits = visits_of(sites, start, span.end)
            came_from = "" if only.source == DIRECT else only.source
            rules.append(PageView.visitor.in_(
                select(visits.c.visitor).where(visits.c.starts, visits.c.referrer == came_from)
            ))
        return start, rules

    async def parts(self, sites: list[str], span: Span, only: Only = Only()) -> dict[str, Counter[str]]:
        """How often each page, source, country and device was there, and without ``only`` each robot and
        each address that failed."""
        found: dict[str, Counter[str]] = {
            kind: Counter() for kind in ("page", "source", "country", "device", "robot", "failed")
        }
        for some in _some_at_once(sites):
            if not only:
                kinds = ("robot", "failed") if span.unit == HOUR else tuple(found)
                rows = await self.session.execute(
                    select(AnalyticsSum.kind, AnalyticsSum.name, func.sum(AnalyticsSum.count))
                    .where(
                        AnalyticsSum.site_id.in_(some), AnalyticsSum.kind.in_(kinds),
                        AnalyticsSum.hour >= span.start // HOUR, AnalyticsSum.hour < span.end // HOUR,
                    )
                    .group_by(AnalyticsSum.kind, AnalyticsSum.name)
                )
                for kind, name, count in rows:
                    found[kind][name] += int(count)
            start, rules = await self._where(some, span, only)
            for kind, query in named_by(some, start, span.end, *rules).items():
                for name, count in await self.session.execute(query):
                    found[kind][name] += count
        return found

    async def online(self, sites: list[str]) -> int:
        """Visitors of the last five minutes."""
        found = 0
        for some in _some_at_once(sites):
            found += await self.session.scalar(
                select(func.count(PageView.visitor.distinct())).where(
                    PageView.site_id.in_(some), PageView.at > int(time()) - 5 * 60
                )
            ) or 0
        return found

    async def views_since(self, sites: list[str], start: int) -> int:
        """How many single page views there are."""
        return sum([
            await self.session.scalar(
                select(func.count()).select_from(PageView).where(PageView.site_id.in_(some), PageView.at >= start)
            ) or 0 for some in _some_at_once(sites)
        ])

    async def known_since(self, sites: list[str]) -> int | None:
        """When the first request was that is still counted, in seconds since 1970."""
        first = [
            hour for some in _some_at_once(sites)
            if (hour := await self.session.scalar(
                select(func.min(AppRequests.hour)).where(AppRequests.site_id.in_(some))
            )) is not None
        ]
        return min(first) * HOUR if first else None


def largest(names: Counter[str], count: int) -> list[tuple[str, int]]:
    """The first ones, and all the others together at the end."""
    rows = sorted(((n, c) for n, c in names.items() if n != OTHER), key=lambda row: (-row[1], row[0]))[:count]
    rest = sum(names.values()) - sum(c for _, c in rows)
    return [*rows, (OTHER, rest)] if rest else rows


def _some_at_once(sites: list[str]) -> Iterator[list[str]]:
    for i in range(0, len(sites), _SITES_AT_ONCE):
        yield sites[i : i + _SITES_AT_ONCE]


def one_if(condition: Any) -> Any:
    return case((condition, 1), else_=0)


def named_by(sites: list[str], start: int, end: int, *only: Any) -> dict[str, Any]:
    """Questions for how often each name was there: pages by views, sources by visits, countries and
    devices by visitors."""
    those = (PageView.site_id.in_(sites), PageView.at >= start, PageView.at < end, *only)
    people = func.count(PageView.visitor.distinct())
    visits = visits_of(sites, start, end, *only)
    return {
        "page": select(PageView.path, func.count()).where(*those).group_by(PageView.path),
        "source": select(visits.c.referrer, func.count()).where(visits.c.starts).group_by(visits.c.referrer),
        "country": select(PageView.country, people).where(*those).group_by(PageView.country),
        "device": select(PageView.device, people).where(*those).group_by(PageView.device),
    }


def visits_of(sites: list[str], start: int, end: int, *only: Any) -> Any:
    """Each page view, with whether a visit starts and ends with it, and how long after the one before
    in its visit it came."""
    of_one = {"partition_by": (PageView.site_id, PageView.visitor), "order_by": (PageView.at, PageView.id)}
    each = (
        select(
            PageView.site_id, PageView.visitor, PageView.referrer, PageView.at,
            func.lag(PageView.at).over(**of_one).label("before"),
            func.lead(PageView.at).over(**of_one).label("after"),
        )
        .where(PageView.site_id.in_(sites), PageView.at >= start, PageView.at < end, *only)
        .subquery()
    )
    starts = or_(each.c.before.is_(None), each.c.at - each.c.before > VISIT_ENDS_AFTER)
    return select(
        each, starts.label("starts"),
        or_(each.c.after.is_(None), each.c.after - each.c.at > VISIT_ENDS_AFTER).label("ends"),
        case((starts, 0), else_=each.c.at - each.c.before).label("seconds"),
    ).subquery()
