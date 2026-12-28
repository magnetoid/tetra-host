"""`/api/v1/repositories/*`: the deploy keys with which a team reads its private repositories.

A repository is named by its address, as a person types it, so it goes in the query or the body.
No answer holds the private half of a key.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, only_asks, require_team_manager
from app.config import get_settings
from app.db import DB_SESSION
from app.models import AdminUser, Tenant
from app.modules.deploys.app_settings import clean_repository
from app.services.audit import record
from app.services.builder import Builder, BuildError
from app.services.deploy_keys import Check, DeployKeys, KeyProblem, KeyView
from app.services.docker_engine import DockerEngineError

router = APIRouter(prefix="/api/v1/repositories", tags=["api"])


class KeyHalfOut(BaseModel):
    public_key: str
    fingerprint: str
    made_at: datetime
    checked_at: datetime | None


class RepositoryKeyOut(BaseModel):
    """Empty ``repository``: the panel knows no SSH address for this one."""

    repository: str
    address: str
    add_url: str
    in_use: KeyHalfOut | None
    waiting: KeyHalfOut | None
    host_fingerprint: str
    offered_host_fingerprint: str


class RepositoryCheckOut(BaseModel):
    readable: bool
    # "", no_access, host_changed, not_public, moved, no_answer or key_lost. It can be read, but not with the
    # new key yet: old_key or public.
    reason: str
    message: str
    key: RepositoryKeyOut


class RepositoryIn(BaseModel):
    repository: str = Field(max_length=500)


class GitHostIn(RepositoryIn):
    # The new one, as the check showed it.
    fingerprint: str = Field(max_length=500)


def _out(view: KeyView) -> RepositoryKeyOut:
    return RepositoryKeyOut.model_validate(view, from_attributes=True)


def _clean(address: str) -> str:
    try:
        return clean_repository(address)
    except DockerEngineError as exc:
        raise HTTPException(status_code=exc.code or 422, detail=exc.message) from exc


def _keys(session: AsyncSession) -> DeployKeys:
    settings = get_settings()
    return DeployKeys(session, Builder(github_token=settings.github_token))


def _refused(problem: KeyProblem) -> HTTPException:
    return HTTPException(status_code=problem.code, detail=problem.message)


@router.get("/key", response_model=RepositoryKeyOut)
async def api_repository_key(
    repository: str = Query(max_length=500),
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> RepositoryKeyOut:
    """The public half of the team's key for a repository, to paste at the Git host."""
    return _out(await _keys(session).get(admin.tenant_id, _clean(repository)))


@router.post("/key", response_model=RepositoryKeyOut, status_code=201)
async def api_make_repository_key(
    payload: RepositoryIn,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(require_team_manager),
) -> RepositoryKeyOut:
    """A new key. One that is in use works until a check passes with the new one."""
    try:
        view = await _keys(session).make(admin.tenant_id, _clean(payload.repository))
    except KeyProblem as problem:
        raise _refused(problem) from problem
    record(session, admin, "deploy_key.make", view.repository, view.waiting.fingerprint if view.waiting else "")
    return _out(view)


@router.delete("/key", status_code=204)
async def api_remove_repository_key(
    repository: str = Query(max_length=500),
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(require_team_manager),
) -> Response:
    """Deploys of this repository go on only if it can be read without a key."""
    keys = _keys(session)
    view = await keys.get(admin.tenant_id, _clean(repository))
    if view.in_use or view.waiting:
        await keys.remove(admin.tenant_id, repository)
        record(session, admin, "deploy_key.remove", view.repository)
    return Response(status_code=204)


@router.post("/check", response_model=RepositoryCheckOut)
@only_asks
async def api_check_repository(
    payload: RepositoryIn,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> RepositoryCheckOut:
    """Whether the team's deploys can read the repository now. Asks the Git host."""
    address = _clean(payload.repository)
    if not get_settings().enable_provider_actions:
        raise HTTPException(status_code=403, detail="Provider actions are disabled (ENABLE_PROVIDER_ACTIONS=false).")
    team = await session.get(Tenant, admin.tenant_id) if admin.tenant_id else None
    try:
        found: Check = await _keys(session).check(
            admin.tenant_id, address, panel_access=bool(team and team.is_platform_scope)
        )
    except KeyProblem as problem:
        raise _refused(problem) from problem
    except BuildError as exc:
        raise HTTPException(status_code=exc.code or 502, detail=exc.message) from exc
    return RepositoryCheckOut(
        readable=found.readable, reason=found.reason, message=found.message, key=_out(found.key)
    )


@router.post("/host", response_model=RepositoryKeyOut)
async def api_accept_git_host(
    payload: GitHostIn,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(require_team_manager),
) -> RepositoryKeyOut:
    """The Git host changed its identity, and this is the right one. Compare the fingerprint with
    what the host's own pages or its administrator say first."""
    try:
        view = await _keys(session).accept_host(admin.tenant_id, _clean(payload.repository), payload.fingerprint)
    except KeyProblem as problem:
        raise _refused(problem) from problem
    record(session, admin, "deploy_key.host", view.repository, view.host_fingerprint)
    return _out(view)
