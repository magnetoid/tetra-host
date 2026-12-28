"""An app's crashes: `/api/v1/apps/{project}/errors` for `tetra` and AI apps, and the Errors card of the console."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, require_plugin
from app.db import DB_SESSION
from app.models import AdminUser
from app.models.workspace import ENV_PRODUCTION
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.errors.schemas import ErrorDiagnosis, ProjectErrors
from app.modules.errors.service import ErrorsService
from app.services.engine_apps import EngineAppNotFound
from app.services.http import ProviderAPIError

router = APIRouter(
    prefix="/api/v1/console/projects", tags=["api"], dependencies=[Depends(require_plugin("errors"))]
)
apps_router = APIRouter(
    prefix="/api/v1/apps", tags=["api"], dependencies=[Depends(require_plugin("errors"))]
)

NO_APP = "Add an app first. Crashes are collected per app."
NEVER_LIVE = "Crashes are collected once the app has been live."
NOT_SET_UP = "Crash reports aren't set up on this server."
SHOWN = 3


class IssueOut(Out):
    id: str
    title: str
    culprit: str
    count: int
    last_seen: str


class ErrorsCardOut(Out):
    """``count`` is how many were seen since the live version went live; ``issues`` the newest."""

    count: int = 0
    note: str = ""
    app: str | None
    dsn: str = ""
    issues: list[IssueOut] = []


class ExplanationOut(Out):
    title: str
    culprit: str
    summary: str
    likely_causes: list[str]
    suggested_fixes: list[str]
    confidence: str
    source: str


def _when(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, EngineAppNotFound):
        return HTTPException(status_code=404, detail="App not found.")
    return HTTPException(status_code=502, detail="Crash reports couldn't be read just now.")


@router.get("/{slug}/cards/errors", response_model=ErrorsCardOut)
async def api_console_errors_card(
    slug: str, request: Request, env: str = ENV_PRODUCTION, app: str | None = None,
    console: ConsoleService = Depends(get_console, scope="function"), session: AsyncSession = DB_SESSION,
) -> ErrorsCardOut:
    """An app's crashes since its live version went live. Without ``app``, the main app's."""
    _, found = await console.find_app(slug, env, app)
    if found is None:
        return ErrorsCardOut(note=NO_APP, app=None)
    stack = found.external_id
    try:
        data = await ErrorsService(request).get_errors_for_project(session, console.team, stack)
    except EngineAppNotFound:
        # The project has it, but only a first deployment that works puts an app on record.
        return ErrorsCardOut(note=NEVER_LIVE, app=stack)
    except ProviderAPIError as exc:
        raise _http(exc) from exc
    if not data.get("configured"):
        return ErrorsCardOut(note=NOT_SET_UP, app=stack)
    if not data.get("ready"):
        return ErrorsCardOut(note=str(data.get("reason") or NOT_SET_UP), app=stack)
    live = await console.live_of(stack)
    since = live.live_at or live.created_at if live else None
    issues = data["issues"]
    seen = [i for i in issues if since is None or ((w := _when(i["last_seen"])) and w >= since)]
    return ErrorsCardOut(
        count=len(seen), app=stack, dsn=data.get("dsn") or "",
        issues=[IssueOut(**{k: i[k] for k in IssueOut.model_fields}) for i in issues[:SHOWN]],
    )


@router.get("/{slug}/errors/{issue_id}/explain", response_model=ExplanationOut)
async def api_console_explain_error(
    slug: str, issue_id: str, request: Request, env: str = ENV_PRODUCTION, app: str | None = None,
    console: ConsoleService = Depends(get_console, scope="function"), session: AsyncSession = DB_SESSION,
) -> ExplanationOut:
    """What a crash likely means and how to fix it: AI when it is set up, else plain rules."""
    _, found = await console.find_app(slug, env, app)
    if found is None:
        raise HTTPException(status_code=404, detail="App not found.")
    try:
        result = await ErrorsService(request).diagnose_error_for_project(
            session, console.team, found.external_id, issue_id
        )
    except (EngineAppNotFound, ProviderAPIError) as exc:
        raise _http(exc) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="That crash isn't among the recent ones.")
    issue, diagnosis = result
    return ExplanationOut(
        title=str(issue.get("title") or ""), culprit=str(issue.get("culprit") or ""), **diagnosis.to_dict()
    )


@apps_router.get("/{project}/errors", response_model=ProjectErrors)
async def api_app_errors(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ProjectErrors:
    service = ErrorsService(request)
    try:
        data = await service.get_errors_for_project(
            session, current_admin.tenant_id, project
        )
    except EngineAppNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="App not found.") from exc
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return ProjectErrors(**data)


@apps_router.get(
    "/{project}/errors/{issue_id}/explain", response_model=ErrorDiagnosis
)
async def api_explain_error(
    project: str,
    issue_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ErrorDiagnosis:
    """Diagnose a captured runtime error and suggest fixes (``tetra ai explain-error``).

    Always runs the offline heuristic analyzer; enriches with the Anthropic API when
    ANTHROPIC_API_KEY is configured (best-effort, falls back to the heuristic)."""
    service = ErrorsService(request)
    try:
        result = await service.diagnose_error_for_project(
            session, current_admin.tenant_id, project, issue_id
        )
    except EngineAppNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="App not found.") from exc
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Error not found, or error tracking is not configured for this app.",
        )
    issue, diagnosis = result
    return ErrorDiagnosis(
        issue_id=issue_id,
        title=str(issue.get("title") or ""),
        culprit=str(issue.get("culprit") or ""),
        **diagnosis.to_dict(),
    )
