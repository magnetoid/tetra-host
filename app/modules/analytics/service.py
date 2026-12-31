"""What an app served and who visited it, from what ``counting`` keeps.

A visit is a visitor's pages with less than half an hour between them. A visitor is known for one
day only, so somebody who comes on three days counts three times.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import time
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AnalyticsSite, AppRequests, PageView
from app.modules.analytics.counting import DAY, HOUR, site_of
from app.services.engine_apps import resolve_engine_app

PERIOD_DAYS: dict[str, int] = {"24h": 1, "7d": 7, "30d": 30, "90d": 90}
USUAL_PERIOD = "7d"
VISIT_ENDS_AFTER = 30 * 60
_TOP = 8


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

    @property
    def start(self) -> int:
        return self.first * self.unit

    def names(self) -> list[str]:
        form = "%Y-%m-%dT%H:00:00Z" if self.unit == HOUR else "%Y-%m-%d"
        return [
            datetime.fromtimestamp((self.first + i) * self.unit, UTC).strftime(form)
            for i in range(self.count)
        ]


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
    # One of each hour or day of the span.
    requests_by: list[int] = field(default_factory=list)
    pageviews_by: list[int] = field(default_factory=list)
    visits_by: list[int] = field(default_factory=list)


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
                "bounce_rate": round(seen.bounces / seen.visits * 100) if seen.visits else 0,
                "avg_seconds": round(seen.seconds / seen.visits) if seen.visits else 0,
            },
            "series": [
                {"date": name, "requests": requests, "pageviews": pages, "sessions": visits}
                for name, requests, pages, visits in zip(
                    span.names(), seen.requests_by, seen.pageviews_by, seen.visits_by, strict=True
                )
            ],
            "top_pages": await self._top_pages(site, span),
            "top_referrers": await self._top_referrers(site, span),
        }

    async def sites_of(self, tenant_id: str) -> dict[str, str]:
        """The ids of the team's apps that have one, by app."""
        rows = await self.session.execute(
            select(AnalyticsSite.project, AnalyticsSite.id).where(AnalyticsSite.tenant_id == tenant_id)
        )
        return dict(rows.tuples().all())

    async def counted(self, sites: list[str]) -> set[str]:
        """Those that the router ever wrote down a request for."""
        return set(
            await self.session.scalars(
                select(AppRequests.site_id).where(AppRequests.site_id.in_(sites)).distinct()
            )
        )

    async def numbers(self, sites: list[str], span: Span) -> dict[str, Numbers]:
        found = {
            site: Numbers(
                requests_by=[0] * span.count, pageviews_by=[0] * span.count, visits_by=[0] * span.count
            )
            for site in sites
        }
        if not sites:
            return found
        # Read once: working out where visits start and end is most of the work.
        views = _views(sites, span)
        part = views.c.at // span.unit
        parts = select(
            views.c.site_id, part, func.count(),
            func.sum(_one(views.c.starts)), func.sum(_one(views.c.starts & views.c.ends)),
            func.sum(case((views.c.starts, 0), else_=views.c.at - views.c.before)),
        ).group_by(views.c.site_id, part)
        for site, at, pages, visits, bounces, seconds in await self.session.execute(parts):
            seen = found[site]
            seen.pageviews += pages
            seen.visits += int(visits)
            seen.bounces += int(bounces)
            seen.seconds += int(seconds)
            # A view may be saved for the next hour while this one is read.
            if 0 <= (place := int(at) - span.first) < span.count:
                seen.pageviews_by[place] = pages
                seen.visits_by[place] = int(visits)
        visitors = (
            select(PageView.site_id, func.count(PageView.visitor.distinct()))
            .where(PageView.site_id.in_(sites), PageView.at >= span.start)
            .group_by(PageView.site_id)
        )
        for site, count in await self.session.execute(visitors):
            found[site].visitors = count
        part = AppRequests.hour * HOUR // span.unit
        served = (
            select(
                AppRequests.site_id, part, func.sum(AppRequests.requests), func.sum(AppRequests.robots),
                func.sum(AppRequests.failed), func.sum(AppRequests.bytes),
            )
            .where(AppRequests.site_id.in_(sites), AppRequests.hour >= span.start // HOUR)
            .group_by(AppRequests.site_id, part)
        )
        for site, at, requests, robots, failed, size in await self.session.execute(served):
            seen = found[site]
            seen.requests += int(requests)
            seen.robots += int(robots)
            seen.failed += int(failed)
            seen.bytes += int(size)
            if 0 <= (place := int(at) - span.first) < span.count:
                seen.requests_by[place] = int(requests)
        return found

    async def _top_pages(self, site: str, span: Span) -> list[dict[str, Any]]:
        rows = await self.session.execute(
            select(PageView.path, func.count())
            .where(PageView.site_id == site, PageView.at >= span.start)
            .group_by(PageView.path)
            .order_by(func.count().desc(), PageView.path)
            .limit(_TOP)
        )
        return [{"label": path, "count": count} for path, count in rows]

    async def _top_referrers(self, site: str, span: Span) -> list[dict[str, Any]]:
        """Counted in visits: only its first page says where a visitor came from."""
        views = _views([site], span)
        rows = await self.session.execute(
            select(views.c.referrer, func.count())
            .where(views.c.starts)
            .group_by(views.c.referrer)
            .order_by(func.count().desc(), views.c.referrer)
            .limit(_TOP)
        )
        return [{"label": website or "(direct)", "count": count} for website, count in rows]


def _one(condition: Any) -> Any:
    return case((condition, 1), else_=0)


def _views(sites: list[str], span: Span) -> Any:
    """Each page view, with whether a visit starts and ends with it."""
    of_one = {"partition_by": (PageView.site_id, PageView.visitor), "order_by": (PageView.at, PageView.id)}
    each = (
        select(
            PageView.site_id, PageView.visitor, PageView.referrer, PageView.at,
            func.lag(PageView.at).over(**of_one).label("before"),
            func.lead(PageView.at).over(**of_one).label("after"),
        )
        .where(PageView.site_id.in_(sites), PageView.at >= span.start)
        .subquery()
    )
    return select(
        each,
        or_(each.c.before.is_(None), each.c.at - each.c.before > VISIT_ENDS_AFTER).label("starts"),
        or_(each.c.after.is_(None), each.c.after - each.c.at > VISIT_ENDS_AFTER).label("ends"),
    ).subquery()
