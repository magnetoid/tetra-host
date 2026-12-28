"""`/api/v1/console/projects/{slug}/cron-jobs`: a project's scheduled tasks and their runs."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_plugin
from app.db import DB_SESSION
from app.models.job import JOB_STATUS_ERROR, JOB_STATUS_OK, ScheduledJob
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.jobs.service import ALLOWED_METHODS, JobError, JobsService
from app.modules.workspaces.service import WorkspaceService
from app.services.audit import record
from app.services.cron import is_valid_cron
from app.services.web_address import is_web_address
from app.times import aware

router = APIRouter(
    prefix="/api/v1/console/projects", tags=["api"], dependencies=[Depends(require_plugin("cron"))]
)

SHOWN_RUNS = 10
NO_NAME = "Give the job a name."
BAD_SCHEDULE = "Write the schedule as five parts: minute, hour, day, month and weekday."
BAD_ADDRESS = "The address must start with https:// or http://."
UNREADABLE_ADDRESS = "This address can't be read. Check how it is written."
BAD_METHOD = "Send it as GET, POST or HEAD."


class JobOut(Out):
    """``ok`` is False when the last run failed."""

    id: str
    name: str
    schedule: str
    url: str
    method: str
    enabled: bool
    last_run: datetime | None
    ok: bool
    detail: str


class JobsOut(Out):
    """``unlinked`` are the team's jobs of no project, made before projects had them."""

    jobs: list[JobOut]
    unlinked: list[JobOut]


class RunOut(Out):
    ok: bool
    detail: str
    duration_ms: int
    at: datetime


class JobIn(BaseModel):
    name: str
    schedule: str
    url: str
    method: str = "GET"


class JobChange(BaseModel):
    schedule: str | None = None
    url: str | None = None
    method: str | None = None
    enabled: bool | None = None


def _view(job: ScheduledJob) -> JobOut:
    return JobOut(
        id=job.id, name=job.name, schedule=job.cron, url=job.url, method=job.method, enabled=job.enabled,
        last_run=job.last_run_at and aware(job.last_run_at), ok=job.last_status != JOB_STATUS_ERROR,
        detail=job.last_detail,
    )


def _check(schedule: str | None, url: str | None, method: str | None) -> None:
    """Refusals in plain words, before the service's own checks."""
    if schedule is not None and not is_valid_cron(schedule):
        raise HTTPException(status_code=422, detail=BAD_SCHEDULE)
    if url is not None and not url.strip().startswith(("https://", "http://")):
        raise HTTPException(status_code=422, detail=BAD_ADDRESS)
    if url is not None and not is_web_address(url):
        raise HTTPException(status_code=422, detail=UNREADABLE_ADDRESS)
    if method is not None and method.upper() not in ALLOWED_METHODS:
        raise HTTPException(status_code=422, detail=BAD_METHOD)


class Jobs:
    def __init__(self, console: ConsoleService, session: AsyncSession) -> None:
        self.console = console
        self.session = session
        self.team = console.team
        self.service = JobsService(session)

    async def project_id(self, slug: str) -> str:
        return (await self.console.find_project(slug)).id

    async def _rows(self, project_id: str | None) -> list[ScheduledJob]:
        """The project's jobs, or with None the team's jobs of no project."""
        linked = (
            ScheduledJob.project_id.is_(None) if project_id is None
            else ScheduledJob.project_id == project_id
        )
        return list(
            await self.session.scalars(
                select(ScheduledJob)
                .where(ScheduledJob.tenant_id == self.team, linked)
                .order_by(ScheduledJob.created_at)
            )
        )

    async def listing(self, slug: str) -> JobsOut:
        project_id = await self.project_id(slug)
        return JobsOut(
            jobs=[_view(j) for j in await self._rows(project_id)],
            unlinked=[_view(j) for j in await self._rows(None)],
        )

    async def _owned(self, job_id: str) -> ScheduledJob:
        job = await self.session.get(ScheduledJob, job_id)
        if job is None or job.tenant_id != self.team:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    async def _in(self, slug: str, job_id: str) -> ScheduledJob:
        job = await self._owned(job_id)
        if job.project_id != await self.project_id(slug):
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    def _record(self, action: str, slug: str, details: str) -> None:
        record(self.session, self.console.admin, action, f"{self.team}/{slug}", details)

    async def add(self, slug: str, payload: JobIn) -> JobOut:
        project_id = await self.project_id(slug)
        WorkspaceService.ensure_can_write(self.console.admin)
        name = " ".join(payload.name.split())
        if not name:
            raise HTTPException(status_code=422, detail=NO_NAME)
        _check(payload.schedule, payload.url, payload.method)
        job = await self.service.create(
            self.team, name=name[:120], cron=payload.schedule, url=payload.url, method=payload.method,
            project_id=project_id,
        )
        self._record("cron.create", slug, f"{job.name}, {job.cron}")
        return _view(job)

    async def change(self, slug: str, job_id: str, payload: JobChange) -> JobOut:
        job = await self._in(slug, job_id)
        WorkspaceService.ensure_can_write(self.console.admin)
        _check(payload.schedule, payload.url, payload.method)
        await self.service.update(
            self.team, job.id, cron=payload.schedule, url=payload.url, method=payload.method,
            enabled=payload.enabled,
        )
        self._record("cron.change", slug, job.name)
        return _view(job)

    async def move(self, slug: str, job_id: str) -> JobOut:
        job = await self._owned(job_id)
        project_id = await self.project_id(slug)
        WorkspaceService.ensure_can_write(self.console.admin)
        if job.project_id is not None and job.project_id != project_id:
            raise HTTPException(status_code=409, detail="This job belongs to another project.")
        job.project_id = project_id
        await self.session.flush()
        self._record("cron.move", slug, job.name)
        return _view(job)

    async def remove(self, slug: str, job_id: str) -> None:
        job = await self._in(slug, job_id)
        WorkspaceService.ensure_can_write(self.console.admin)
        await self.service.delete(self.team, job.id)
        self._record("cron.delete", slug, job.name)

    async def runs(self, slug: str, job_id: str) -> list[RunOut]:
        job = await self._in(slug, job_id)
        rows = await self.service.list_runs(self.team, job.id, limit=SHOWN_RUNS)
        return [
            RunOut(ok=r.status == JOB_STATUS_OK, detail=r.detail, duration_ms=r.duration_ms, at=aware(r.started_at))
            for r in rows
        ]


def get_jobs(
    console: ConsoleService = Depends(get_console, scope="function"), session: AsyncSession = DB_SESSION
) -> Jobs:
    return Jobs(console, session)


_Jobs = Depends(get_jobs)


@router.get("/{slug}/cron-jobs", response_model=JobsOut)
async def api_console_cron_jobs(slug: str, jobs: Jobs = _Jobs) -> JobsOut:
    return await jobs.listing(slug)


@router.post("/{slug}/cron-jobs", response_model=JobOut, status_code=201)
async def api_console_add_cron_job(slug: str, payload: JobIn, jobs: Jobs = _Jobs) -> JobOut:
    try:
        return await jobs.add(slug, payload)
    except JobError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.patch("/{slug}/cron-jobs/{job_id}", response_model=JobOut)
async def api_console_change_cron_job(
    slug: str, job_id: str, payload: JobChange, jobs: Jobs = _Jobs
) -> JobOut:
    try:
        return await jobs.change(slug, job_id, payload)
    except JobError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{slug}/cron-jobs/{job_id}/move", response_model=JobOut)
async def api_console_move_cron_job(slug: str, job_id: str, jobs: Jobs = _Jobs) -> JobOut:
    """A job of no project comes into this one."""
    return await jobs.move(slug, job_id)


@router.delete("/{slug}/cron-jobs/{job_id}", status_code=204, response_class=Response)
async def api_console_delete_cron_job(slug: str, job_id: str, jobs: Jobs = _Jobs) -> Response:
    await jobs.remove(slug, job_id)
    return Response(status_code=204)


@router.get("/{slug}/cron-jobs/{job_id}/runs", response_model=list[RunOut])
async def api_console_cron_job_runs(slug: str, job_id: str, jobs: Jobs = _Jobs) -> list[RunOut]:
    """The newest runs first."""
    return await jobs.runs(slug, job_id)
