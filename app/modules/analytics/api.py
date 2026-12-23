"""`/api/v1/console/...`: visitors, for a project's Analytics tab and card and for the page of all apps."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_plugin
from app.db import DB_SESSION
from app.models.workspace import ENV_PRODUCTION, KIND_APP
from app.modules.analytics.service import USUAL_PERIOD, AnalyticsService, Numbers, Span
from app.modules.console.routes import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.workspaces.service import WorkspaceService
from app.services.engine_apps import EngineAppNotFound

router = APIRouter(
    prefix="/api/v1/console", tags=["api"], dependencies=[Depends(require_plugin("analytics"))]
)

NO_APP = "Add an app first. Visitors are counted per app."
NEVER_LIVE = "Visitors are counted once the app has been live."


class DayOut(Out):
    date: str
    pageviews: int
    visits: int


class CountOut(Out):
    label: str
    count: int


class AnalyticsOut(Out):
    """``note`` says why there is nothing to show; the numbers are then 0."""

    note: str = ""
    period: str
    app: str | None
    visitors: int = 0
    pageviews: int = 0
    visits: int = 0
    bounce_rate: int = 0
    average_seconds: int = 0
    days: list[DayOut] = []
    top_pages: list[CountOut] = []
    top_referrers: list[CountOut] = []
    snippet: str = ""


class VisitorsCardOut(Out):
    total: int
    days: list[int]
    note: str = ""


class AppVisitorsOut(Out):
    """``counted`` is whether any page of it was ever counted."""

    name: str
    address: str
    visitors: int
    pageviews: int
    counted: bool


class ProjectVisitorsOut(Out):
    """The sums of its apps. ``days`` are the visits of each day, or hour."""

    slug: str
    name: str
    visitors: int = 0
    pageviews: int = 0
    days: list[int]
    apps: list[AppVisitorsOut] = []


class AllVisitorsOut(Out):
    period: str
    visitors: int = 0
    pageviews: int = 0
    projects: list[ProjectVisitorsOut] = []


async def _read(
    session: AsyncSession, console: ConsoleService, slug: str, env: str, app: str | None, period: str,
) -> AnalyticsOut:
    period = Span.of(period).period
    _, found = await console.find_app(slug, env, app)
    if found is None:
        return AnalyticsOut(note=NO_APP, period=period, app=None)
    stack = found.external_id
    try:
        data = await AnalyticsService(session).get_analytics_for_project(
            console.team, stack, period=period
        )
    except EngineAppNotFound:
        # The project has it, but only a first deployment that works puts an app on record.
        return AnalyticsOut(note=NEVER_LIVE, period=period, app=stack)
    summary = data["summary"]
    return AnalyticsOut(
        period=period, app=stack,
        visitors=summary["visitors"], pageviews=summary["pageviews"], visits=summary["visits"],
        bounce_rate=summary["bounce_rate"], average_seconds=summary["avg_seconds"],
        days=[DayOut(date=d["date"], pageviews=d["pageviews"], visits=d["sessions"]) for d in data["series"]],
        top_pages=[CountOut(**m) for m in data["top_pages"]],
        top_referrers=[CountOut(**m) for m in data["top_referrers"]],
        snippet=data["tracking_snippet"],
    )


@router.get("/projects/{slug}/analytics", response_model=AnalyticsOut)
async def api_console_analytics(
    slug: str, env: str = ENV_PRODUCTION, app: str | None = None,
    period: str = USUAL_PERIOD, console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> AnalyticsOut:
    """An app's visitors over ``period`` (24h, 7d, 30d or 90d; anything else is 7d)."""
    return await _read(session, console, slug, env, app, period)


@router.get("/projects/{slug}/cards/visitors", response_model=VisitorsCardOut)
async def api_console_visitors_card(
    slug: str, env: str = ENV_PRODUCTION,
    console: ConsoleService = Depends(get_console, scope="function"), session: AsyncSession = DB_SESSION,
) -> VisitorsCardOut:
    """The last 7 days of the main app, for Overview."""
    seen = await _read(session, console, slug, env, None, USUAL_PERIOD)
    return VisitorsCardOut(total=seen.visitors, days=[d.visits for d in seen.days], note=seen.note)


@router.get("/analytics", response_model=AllVisitorsOut)
async def api_console_all_analytics(
    period: str = USUAL_PERIOD, console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> AllVisitorsOut:
    """The visitors of all the team's apps in production, by project."""
    span = Span.of(period)
    analytics = AnalyticsService(session)
    sites = await analytics.sites_of(console.team)
    numbers = await analytics.numbers(list(sites.values()), span)
    counted = await analytics.counted(list(sites.values()))
    projects: dict[str, ProjectVisitorsOut] = {}
    for row in await WorkspaceService(session).list_apps(tenant_id=console.team):
        if row.app.kind != KIND_APP or row.environment.slug != ENV_PRODUCTION:
            continue
        site = sites.get(row.app.external_id, "")
        seen = numbers.get(site) or Numbers(visits_by=[0] * span.count)
        project = projects.setdefault(
            row.project.id,
            ProjectVisitorsOut(slug=row.project.slug, name=row.project.name, days=[0] * span.count),
        )
        project.visitors += seen.visitors
        project.pageviews += seen.pageviews
        project.days = [a + b for a, b in zip(project.days, seen.visits_by, strict=True)]
        project.apps.append(AppVisitorsOut(
            name=row.app.external_id, address=row.app.domain, visitors=seen.visitors,
            pageviews=seen.pageviews, counted=site in counted,
        ))
    found = list(projects.values())
    return AllVisitorsOut(
        period=span.period, projects=found,
        visitors=sum(p.visitors for p in found), pageviews=sum(p.pageviews for p in found),
    )
