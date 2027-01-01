"""What the console shows of analytics: a project's tab and card, and the page of all apps; and the
numbers of one app, with what Cloudflare counted for its domains."""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, require_plugin
from app.db import DB_SESSION
from app.models import AdminUser
from app.models.workspace import ENV_PRODUCTION, KIND_APP
from app.modules.analytics.at_cloudflare import AtCloudflare, at_cloudflare
from app.modules.analytics.report import Report, TooMany, report
from app.modules.analytics.schemas import ProjectAnalytics
from app.modules.analytics.service import USUAL_PERIOD, AnalyticsService, Numbers, Only, Span
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.services.engine_apps import EngineAppNotFound
from app.services.refusals import Refused
from app.services.slow_answers import kept_when_slow

router = APIRouter(
    prefix="/api/v1/console", tags=["api"], dependencies=[Depends(require_plugin("analytics"))]
)
apps_router = APIRouter(
    prefix="/api/v1/apps", tags=["api"], dependencies=[Depends(require_plugin("analytics"))]
)

NO_APP = "Add an app first. Visitors are counted per app."
NEVER_LIVE = "Visitors are counted once the app has been live."


class DayOut(Out):
    date: str
    requests: int
    pageviews: int
    visits: int


class CountOut(Out):
    label: str
    count: int


class AnalyticsOut(Out):
    """``note`` says why there is nothing to show; the numbers are then 0. ``requests`` are all that
    was served, with pictures, scripts and robots. ``counted`` is whether there ever was one."""

    note: str = ""
    period: str
    app: str | None
    counted: bool = False
    requests: int = 0
    robots: int = 0
    failed: int = 0
    bytes: int = 0
    visitors: int = 0
    pageviews: int = 0
    visits: int = 0
    bounce_rate: int = 0
    average_seconds: int = 0
    days: list[DayOut] = []
    top_pages: list[CountOut] = []
    top_referrers: list[CountOut] = []


class VisitorsTotalsOut(Out):
    """What was served is None when the answer is narrowed down: it isn't known of whom it was."""

    visitors: int
    pageviews: int
    visits: int
    bounce_rate: int
    average_seconds: int
    requests: int | None
    robots: int | None
    failed: int | None
    bytes: int | None
    # Half of all answers took less than so many milliseconds: "100", "300", "1000" or "3000", else "more".
    typical: str | None


class VisitorsPointOut(Out):
    """An hour or a day."""

    date: str
    visits: int
    pageviews: int
    requests: int | None


class VisitorsChangeOut(Out):
    """In percent against the time as long before, without the running hour or day."""

    visitors: int | None = None
    pageviews: int | None = None
    visits: int | None = None
    requests: int | None = None
    failed: int | None = None


class AnalyticsReportOut(Out):
    """Everything that Analytics shows. ``counted`` is whether a request was ever counted."""

    note: str = ""
    period: str
    app: str | None = None
    counted: bool = False
    online: int = 0
    totals: VisitorsTotalsOut
    change: VisitorsChangeOut
    days: list[VisitorsPointOut]
    days_before: list[VisitorsPointOut] | None = None
    pages: list[CountOut] = []
    sources: list[CountOut] = []
    countries: list[CountOut] = []
    devices: list[CountOut] = []
    robots: list[CountOut] = []
    failed_addresses: list[CountOut] = []


class VisitorsCardOut(Out):
    total: int
    days: list[int]
    note: str = ""


class AppVisitorsOut(Out):
    """``counted`` is whether any request to it was ever counted."""

    name: str
    address: str
    requests: int
    visitors: int
    pageviews: int
    counted: bool


class ProjectVisitorsOut(Out):
    """The sums of its apps. ``days`` are the visits of each day, or hour, and ``requests_by`` the requests."""

    slug: str
    name: str
    requests: int = 0
    visitors: int = 0
    pageviews: int = 0
    days: list[int]
    requests_by: list[int]
    apps: list[AppVisitorsOut] = []


class AllVisitorsOut(Out):
    period: str
    requests: int = 0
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
        period=period, app=stack, counted=data["counted"], requests=summary["requests"],
        robots=summary["robots"], failed=summary["failed"], bytes=summary["bytes"],
        visitors=summary["visitors"], pageviews=summary["pageviews"], visits=summary["visits"],
        bounce_rate=summary["bounce_rate"], average_seconds=summary["avg_seconds"],
        days=[
            DayOut(date=d["date"], requests=d["requests"], pageviews=d["pageviews"], visits=d["sessions"])
            for d in data["series"]
        ],
        top_pages=[CountOut(**m) for m in data["top_pages"]],
        top_referrers=[CountOut(**m) for m in data["top_referrers"]],
    )


@router.get("/projects/{slug}/analytics", response_model=AnalyticsOut)
async def api_console_analytics(
    slug: str, env: str = ENV_PRODUCTION, app: str | None = None,
    period: str = USUAL_PERIOD, console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> AnalyticsOut:
    """An app's visitors over ``period`` (24h, 7d, 30d, 90d or 12m; anything else is 7d)."""
    return await _read(session, console, slug, env, app, period)


@router.get("/projects/{slug}/analytics/cloudflare", response_model=AtCloudflare)
async def api_console_at_cloudflare(
    slug: str, request: Request, env: str = ENV_PRODUCTION, app: str | None = None,
    period: str = USUAL_PERIOD, console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> AtCloudflare:
    """What Cloudflare counted for the app's own domains. Apart from the panel's numbers, which
    needn't wait for Cloudflare."""
    _, found = await console.find_app(slug, env, app)
    if found is None:
        return AtCloudflare()
    try:
        return await at_cloudflare(request, session, console.team, found.external_id, period)
    except EngineAppNotFound:
        return AtCloudflare()


def _points(span: Span, seen: Numbers, narrowed: bool) -> list[VisitorsPointOut]:
    return [
        VisitorsPointOut(date=date, visits=visits, pageviews=pages, requests=None if narrowed else requests)
        for date, visits, pages, requests in zip(
            span.names(), seen.visits_by, seen.pageviews_by, seen.requests_by, strict=True
        )
    ]


def _report_out(made: Report, *, note: str = "", app: str | None = None) -> AnalyticsReportOut:
    now, narrowed = made.now, bool(made.only)
    return AnalyticsReportOut(
        note=note, period=made.span.period, app=app, counted=made.counted, online=made.online,
        totals=VisitorsTotalsOut(
            visitors=now.visitors, pageviews=now.pageviews, visits=now.visits, bounce_rate=now.bounce_rate,
            average_seconds=now.average_seconds, typical=made.typical,
            **({name: None if narrowed else getattr(now, name) for name in ("requests", "robots", "failed", "bytes")}),
        ),
        change=VisitorsChangeOut(**made.change), days=_points(made.span, now, narrowed),
        days_before=_points(made.span.before(), made.before, narrowed) if made.before else None,
        **{part: [CountOut(label=name, count=n) for name, n in rows] for part, rows in made.parts.items()},
    )


def asked_only(page: str = "", source: str = "", country: str = "", device: str = "") -> Only:
    """``country`` and ``device`` are "unknown" for what isn't known, ``source`` "(direct)"."""
    return Only(page=page, source=source, country=country, device=device)


async def _report_of_team(
    session: AsyncSession, console: ConsoleService, period: str, project: str, app: str, only: Only
) -> Report:
    """Of the team's apps in production, or those of a project, or of the one app called ``app``."""
    await console.refresh_index()
    span = Span.of(period)

    async def work() -> Report:
        sites = await AnalyticsService(session).sites_of(console.team)
        rows = await console.workspaces.list_apps(tenant_id=console.team)
        apps = {
            row.app.external_id for row in rows
            if row.app.kind == KIND_APP and (row.app.external_id == app if app else (
                row.environment.slug == ENV_PRODUCTION and project in ("", row.project.slug)
            ))
        }
        if app and not apps:
            raise Refused("App not found.", 404)
        return await report(session, [site for app, site in sites.items() if app in apps], span, only)

    if project:
        await console.find_project(project)
    return await kept_when_slow(("analytics report", console.team, span.period, project, app, only), work)


@router.get("/analytics/report", response_model=AnalyticsReportOut)
async def api_console_analytics_report(
    period: str = USUAL_PERIOD, project: str = "", app: str = "", only: Only = Depends(asked_only),
    console: ConsoleService = Depends(get_console, scope="function"), session: AsyncSession = DB_SESSION,
) -> AnalyticsReportOut:
    """All the team's apps in production together, or those of one ``project``, or one ``app``,
    over ``period`` (24h, 7d, 30d, 90d or 12m). Narrowed down it is what visitors did who opened ``page`` or came from there."""
    try:
        return _report_out(await _report_of_team(session, console, period, project, app, only))
    except TooMany as exc:
        return _report_out(await report(session, [], Span.of(period), only), note=exc.message)


@router.get("/analytics/report.csv", response_class=Response)
async def api_console_analytics_report_csv(
    period: str = USUAL_PERIOD, project: str = "", app: str = "", only: Only = Depends(asked_only),
    console: ConsoleService = Depends(get_console, scope="function"), session: AsyncSession = DB_SESSION,
) -> Response:
    made = await _report_of_team(session, console, period, project, app, only)
    return Response(
        content=made.as_csv(), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="analytics-{made.span.period}.csv"'},
    )


@router.get("/projects/{slug}/analytics/report", response_model=AnalyticsReportOut)
async def api_console_app_report(
    slug: str, env: str = ENV_PRODUCTION, app: str | None = None, period: str = USUAL_PERIOD,
    only: Only = Depends(asked_only), console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> AnalyticsReportOut:
    """The same of one app, without ``app`` of the environment's main one."""
    span = Span.of(period)
    _, found = await console.find_app(slug, env, app)
    if found is None:
        return _report_out(await report(session, [], span, only), note=NO_APP)
    stack = found.external_id
    site = (await AnalyticsService(session).sites_of(console.team)).get(stack)

    async def work() -> Report:
        return await report(session, [site] if site else [], span, only)

    try:
        made = await kept_when_slow(("analytics report", console.team, span.period, slug, env, stack, only), work)
    except TooMany as exc:
        return _report_out(await report(session, [], span, only), note=exc.message, app=stack)
    return _report_out(made, app=stack)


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
    await console.refresh_index()
    return await kept_when_slow(
        ("analytics", console.team, span.period), lambda: _all_visitors(session, console, span)
    )


async def _all_visitors(session: AsyncSession, console: ConsoleService, span: Span) -> AllVisitorsOut:
    analytics = AnalyticsService(session)
    sites = await analytics.sites_of(console.team)
    numbers = await analytics.numbers(list(sites.values()), span)
    counted = await analytics.counted(list(sites.values()))
    projects: dict[str, ProjectVisitorsOut] = {}
    for row in await console.workspaces.list_apps(tenant_id=console.team):
        if row.app.kind != KIND_APP or row.environment.slug != ENV_PRODUCTION:
            continue
        site = sites.get(row.app.external_id, "")
        seen = numbers.get(site) or Numbers.none(span)
        project = projects.setdefault(
            row.project.id,
            ProjectVisitorsOut(
                slug=row.project.slug, name=row.project.name, days=[0] * span.count, requests_by=[0] * span.count,
            ),
        )
        project.requests += seen.requests
        project.visitors += seen.visitors
        project.pageviews += seen.pageviews
        project.days = [a + b for a, b in zip(project.days, seen.visits_by, strict=True)]
        project.requests_by = [a + b for a, b in zip(project.requests_by, seen.requests_by, strict=True)]
        project.apps.append(AppVisitorsOut(
            name=row.app.external_id, address=row.app.domain, requests=seen.requests,
            visitors=seen.visitors, pageviews=seen.pageviews, counted=site in counted,
        ))
    found = list(projects.values())
    return AllVisitorsOut(
        period=span.period, projects=found, requests=sum(p.requests for p in found),
        visitors=sum(p.visitors for p in found), pageviews=sum(p.pageviews for p in found),
    )


@apps_router.get("/{project}/analytics/cloudflare", response_model=AtCloudflare)
async def api_app_at_cloudflare(
    project: str, request: Request, period: str = USUAL_PERIOD, session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> AtCloudflare:
    """What Cloudflare counted for the app's own domains that are in the team's Cloudflare."""
    return await at_cloudflare(request, session, admin.tenant_id, project, period)


@apps_router.get("/{project}/analytics", response_model=ProjectAnalytics)
async def api_app_analytics(
    project: str,
    period: str = "7d",
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ProjectAnalytics:
    data = await AnalyticsService(session).get_analytics_for_project(
        current_admin.tenant_id, project, period=period
    )
    return ProjectAnalytics(**data)
