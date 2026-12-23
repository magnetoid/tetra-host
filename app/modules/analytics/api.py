"""`/api/v1/console/projects/{slug}/...`: an app's visitors, for the console's Analytics tab and card."""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_plugin
from app.db import DB_SESSION
from app.models.workspace import ENV_PRODUCTION
from app.modules.analytics.service import PERIOD_DAYS, AnalyticsService
from app.modules.console.routes import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.services.engine_apps import EngineAppNotFound
from app.services.http import ProviderAPIError

router = APIRouter(
    prefix="/api/v1/console/projects", tags=["api"], dependencies=[Depends(require_plugin("analytics"))]
)

NO_APP = "Add an app first. Visitors are counted per app."
NEVER_LIVE = "Visitors are counted once the app has been live."
NOT_SET_UP = "Visitor counting isn't set up on this server."
CARD_PERIOD = "7d"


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


async def _read(
    request: Request, session: AsyncSession, console: ConsoleService,
    slug: str, env: str, app: str | None, period: str,
) -> AnalyticsOut:
    _, found = await console.find_app(slug, env, app)
    if found is None:
        return AnalyticsOut(note=NO_APP, period=period, app=None)
    stack = found.external_id
    try:
        data = await AnalyticsService(request).get_analytics_for_project(
            session, console.team, stack, period=period
        )
    except EngineAppNotFound:
        # The project has it, but only a first deployment that works puts an app on record.
        return AnalyticsOut(note=NEVER_LIVE, period=period, app=stack)
    except ProviderAPIError as exc:
        raise HTTPException(status_code=502, detail="Visitor counts couldn't be read just now.") from exc
    if not data.get("configured"):
        return AnalyticsOut(note=NOT_SET_UP, period=period, app=stack)
    if not data.get("ready"):
        return AnalyticsOut(note=str(data.get("reason") or NOT_SET_UP), period=period, app=stack)
    summary = data["summary"]
    return AnalyticsOut(
        period=period, app=stack,
        visitors=summary["visitors"], pageviews=summary["pageviews"], visits=summary["visits"],
        bounce_rate=summary["bounce_rate"], average_seconds=summary["avg_seconds"],
        days=[DayOut(date=d["date"], pageviews=d["pageviews"], visits=d["sessions"]) for d in data["series"]],
        top_pages=[CountOut(**m) for m in data["top_pages"]],
        top_referrers=[CountOut(**m) for m in data["top_referrers"]],
        snippet=data.get("tracking_snippet", ""),
    )


@router.get("/{slug}/analytics", response_model=AnalyticsOut)
async def api_console_analytics(
    slug: str, request: Request, env: str = ENV_PRODUCTION, app: str | None = None,
    period: str = CARD_PERIOD, console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> AnalyticsOut:
    """An app's visitors over ``period`` (24h, 7d, 30d or 90d; anything else is 7d)."""
    period = period if period in PERIOD_DAYS else CARD_PERIOD
    return await _read(request, session, console, slug, env, app, period)


@router.get("/{slug}/cards/visitors", response_model=VisitorsCardOut)
async def api_console_visitors_card(
    slug: str, request: Request, env: str = ENV_PRODUCTION,
    console: ConsoleService = Depends(get_console, scope="function"), session: AsyncSession = DB_SESSION,
) -> VisitorsCardOut:
    """The last 7 days of the main app, for Overview."""
    seen = await _read(request, session, console, slug, env, None, CARD_PERIOD)
    return VisitorsCardOut(total=seen.visitors, days=[d.visits for d in seen.days], note=seen.note)
