"""`/api/v1/jobs`: a team's scheduled tasks. What a project shows of them is in ``project_api.py``."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import paginate, project_of, when
from app.api.deps import get_current_api_admin, require_plugin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.jobs.schemas import (
    JobCreateRequest,
    JobRunSummary,
    JobUpdateRequest,
    ScheduledJobSummary,
)
from app.modules.jobs.service import JobError, JobsService
from app.services.project_links import project_slugs

router = APIRouter(prefix="/api/v1", tags=["api"], dependencies=[Depends(require_plugin("cron"))])


def _job_summary(job, projects: dict[str, str] | None = None) -> ScheduledJobSummary:
    return ScheduledJobSummary(
        project=(projects or {}).get(job.project_id or "", ""),
        id=job.id, name=job.name, cron=job.cron, url=job.url, method=job.method,
        enabled=job.enabled,
        last_run_at=when(job.last_run_at),
        last_status=job.last_status, last_detail=job.last_detail,
    )


@router.get("/jobs", response_model=list[ScheduledJobSummary])
async def api_list_jobs(
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[ScheduledJobSummary]:
    jobs = await JobsService(session).list_for_tenant(current_admin.tenant_id)
    projects = await project_slugs(session, current_admin.tenant_id or "")
    return paginate(response, [_job_summary(j, projects) for j in jobs], limit, offset)


@router.post("/jobs", response_model=ScheduledJobSummary)
async def api_create_job(
    payload: JobCreateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ScheduledJobSummary:
    project_id = await project_of(session, current_admin, payload.project)
    try:
        job = await JobsService(session).create(
            current_admin.tenant_id,
            name=payload.name, cron=payload.cron, url=payload.url, method=payload.method,
            project_id=project_id,
        )
    except JobError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _job_summary(job, {project_id: payload.project} if project_id else {})


@router.patch("/jobs/{job_id}", response_model=ScheduledJobSummary)
async def api_update_job(
    job_id: str,
    payload: JobUpdateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ScheduledJobSummary:
    try:
        job = await JobsService(session).update(
            current_admin.tenant_id, job_id,
            cron=payload.cron, url=payload.url, method=payload.method, enabled=payload.enabled,
        )
    except JobError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _job_summary(job, await project_slugs(session, current_admin.tenant_id or ""))


@router.delete("/jobs/{job_id}")
async def api_delete_job(
    job_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    try:
        await JobsService(session).delete(current_admin.tenant_id, job_id)
    except JobError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return {"ok": True}


@router.get("/jobs/{job_id}/runs", response_model=list[JobRunSummary])
async def api_job_runs(
    job_id: str,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[JobRunSummary]:
    try:
        runs = await JobsService(session).list_runs(current_admin.tenant_id, job_id)
    except JobError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    items = [
        JobRunSummary(
            status=r.status, detail=r.detail, duration_ms=r.duration_ms,
            started_at=when(r.started_at),
        )
        for r in runs
    ]
    return paginate(response, items, limit, offset)
