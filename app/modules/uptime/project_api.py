"""`/api/v1/console/projects/{slug}/...`: a project's uptime checks, their history and its card."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_plugin
from app.db import DB_SESSION
from app.models import NotificationChannel, UptimeMonitor
from app.models.uptime import HISTORY_DAYS, UPTIME_DOWN, UptimeChange
from app.models.workspace import ENV_PRODUCTION
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.workspaces.service import WorkspaceService
from app.services.audit import record
from app.services.uptime import APP_DOWN, UptimeService
from app.services.web_address import is_web_address, without_secrets
from app.times import aware

router = APIRouter(
    prefix="/api/v1/console/projects", tags=["api"], dependencies=[Depends(require_plugin("uptime"))]
)

# Outages on the card are counted over this many days.
CARD_DAYS = 30
SHOWN_CHANGES = 10


class ChangeOut(Out):
    status: str
    at: datetime


class UptimeCheckOut(Out):
    id: str
    name: str
    url: str
    enabled: bool
    status: str
    checked_at: datetime | None
    latency_ms: int
    detail: str
    changes: list[ChangeOut] = []


class UptimeOut(Out):
    """``unlinked`` are the team's checks of no project, made before projects had them."""

    checks: list[UptimeCheckOut]
    unlinked: list[UptimeCheckOut]
    alerts_to: list[str]


class CardCheckOut(Out):
    name: str
    status: str


class UptimeCardOut(Out):
    """``since`` is when the project's checks were first checked, None before that."""

    checks: list[CardCheckOut]
    outages: int
    since: datetime | None


class CheckIn(BaseModel):
    name: str = ""
    url: str


class CheckChange(BaseModel):
    enabled: bool


def _clean(payload: CheckIn) -> tuple[str, str]:
    url = payload.url.strip()
    if not url.startswith(("https://", "http://")) or len(url) <= len("https://") or len(url) > 2048:
        raise HTTPException(status_code=422, detail="The address must start with https:// or http://.")
    if not is_web_address(url):
        raise HTTPException(status_code=422, detail="This address can't be read. Check how it is written.")
    name = " ".join(payload.name.split())[:120] or url.split("://", 1)[1].split("/", 1)[0]
    return name, url


def _wants_alerts(events: str) -> bool:
    return events.strip() in ("", "*") or APP_DOWN in [e.strip() for e in events.split(",")]


class Checks:
    def __init__(self, console: ConsoleService, session: AsyncSession) -> None:
        self.console = console
        self.session = session
        self.team = console.team

    async def project_id(self, slug: str) -> str:
        return (await self.console.find_project(slug)).id

    async def _rows(self, project_id: str | None) -> list[UptimeMonitor]:
        """The project's checks, or with None the team's checks of no project."""
        linked = (
            UptimeMonitor.project_id.is_(None) if project_id is None
            else UptimeMonitor.project_id == project_id
        )
        return list(
            await self.session.scalars(
                select(UptimeMonitor)
                .where(UptimeMonitor.tenant_id == self.team, linked)
                .order_by(UptimeMonitor.created_at)
            )
        )

    async def _changes(self, ids: list[str]) -> dict[str, list[UptimeChange]]:
        found: dict[str, list[UptimeChange]] = {i: [] for i in ids}
        rows = await self.session.scalars(
            select(UptimeChange)
            .where(
                UptimeChange.monitor_id.in_(ids),
                UptimeChange.at >= datetime.now(UTC) - timedelta(days=HISTORY_DAYS),
            )
            .order_by(UptimeChange.at.desc())
        )
        for change in rows:
            found[change.monitor_id].append(change)
        return found

    async def view(self, rows: list[UptimeMonitor]) -> list[UptimeCheckOut]:
        changes = await self._changes([m.id for m in rows])
        return [
            UptimeCheckOut(
                id=m.id, name=m.name, url=m.url, enabled=m.enabled, status=m.status,
                checked_at=m.last_checked_at and aware(m.last_checked_at),
                latency_ms=m.last_latency_ms, detail=m.last_detail,
                changes=[ChangeOut(status=c.status, at=aware(c.at)) for c in changes[m.id][:SHOWN_CHANGES]],
            )
            for m in rows
        ]

    async def _alerts_to(self) -> list[str]:
        hooks = await self.session.scalars(
            select(NotificationChannel)
            .where(NotificationChannel.tenant_id == self.team, NotificationChannel.enabled.is_(True))
            .order_by(NotificationChannel.created_at)
        )
        return [h.name for h in hooks if _wants_alerts(h.events or "")]

    async def listing(self, slug: str) -> UptimeOut:
        project_id = await self.project_id(slug)
        return UptimeOut(
            checks=await self.view(await self._rows(project_id)),
            unlinked=await self.view(await self._rows(None)),
            alerts_to=await self._alerts_to(),
        )

    async def card(self, slug: str) -> UptimeCardOut:
        rows = await self._rows(await self.project_id(slug))
        ids = [m.id for m in rows]
        outages = await self.session.scalar(
            select(func.count(UptimeChange.id)).where(
                UptimeChange.monitor_id.in_(ids), UptimeChange.status == UPTIME_DOWN,
                UptimeChange.at >= datetime.now(UTC) - timedelta(days=CARD_DAYS),
            )
        )
        # Not from the changes: a check that never changes has none once they expire.
        since = min((m.counting_since for m in rows if m.counting_since), default=None)
        return UptimeCardOut(
            checks=[CardCheckOut(name=m.name, status=m.status) for m in rows if m.enabled],
            outages=int(outages or 0), since=since and aware(since),
        )

    async def _owned(self, check_id: str) -> UptimeMonitor:
        found = await UptimeService(self.session).get(self.team, check_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Check not found.")
        return found

    async def _in(self, slug: str, check_id: str) -> UptimeMonitor:
        found = await self._owned(check_id)
        if found.project_id != await self.project_id(slug):
            raise HTTPException(status_code=404, detail="Check not found.")
        return found

    async def _one(self, monitor: UptimeMonitor) -> UptimeCheckOut:
        return (await self.view([monitor]))[0]

    async def add(self, slug: str, payload: CheckIn) -> UptimeCheckOut:
        project_id = await self.project_id(slug)
        WorkspaceService.ensure_can_write(self.console.admin)
        name, url = _clean(payload)
        monitor = await UptimeService(self.session).create(self.team, name=name, url=url, project_id=project_id)
        record(self.session, self.console.admin, "uptime.create", f"{self.team}/{slug}", f"{name}, {without_secrets(url)}")
        return await self._one(monitor)

    async def change(self, slug: str, check_id: str, payload: CheckChange) -> UptimeCheckOut:
        monitor = await self._in(slug, check_id)
        WorkspaceService.ensure_can_write(self.console.admin)
        monitor.enabled = payload.enabled
        await self.session.flush()
        record(
            self.session, self.console.admin, "uptime.resume" if payload.enabled else "uptime.pause",
            f"{self.team}/{slug}", monitor.name,
        )
        return await self._one(monitor)

    async def move(self, slug: str, check_id: str) -> UptimeCheckOut:
        monitor = await self._owned(check_id)
        project_id = await self.project_id(slug)
        WorkspaceService.ensure_can_write(self.console.admin)
        if monitor.project_id is not None and monitor.project_id != project_id:
            raise HTTPException(status_code=409, detail="This check belongs to another project.")
        monitor.project_id = project_id
        await self.session.flush()
        record(self.session, self.console.admin, "uptime.move", f"{self.team}/{slug}", monitor.name)
        return await self._one(monitor)

    async def remove(self, slug: str, check_id: str) -> None:
        monitor = await self._in(slug, check_id)
        WorkspaceService.ensure_can_write(self.console.admin)
        await UptimeService(self.session).delete(self.team, monitor.id)
        record(self.session, self.console.admin, "uptime.delete", f"{self.team}/{slug}", monitor.name)


def get_checks(
    console: ConsoleService = Depends(get_console, scope="function"), session: AsyncSession = DB_SESSION
) -> Checks:
    return Checks(console, session)


_Checks = Depends(get_checks)


@router.get("/{slug}/cards/uptime", response_model=UptimeCardOut)
async def api_console_uptime_card(slug: str, env: str = ENV_PRODUCTION, checks: Checks = _Checks) -> UptimeCardOut:
    """The project's checks as they stand, and its outages in the last 30 days."""
    return await checks.card(slug)


@router.get("/{slug}/uptime", response_model=UptimeOut)
async def api_console_uptime(slug: str, checks: Checks = _Checks) -> UptimeOut:
    return await checks.listing(slug)


@router.post("/{slug}/uptime", response_model=UptimeCheckOut, status_code=201)
async def api_console_add_check(slug: str, payload: CheckIn, checks: Checks = _Checks) -> UptimeCheckOut:
    return await checks.add(slug, payload)


@router.patch("/{slug}/uptime/{check_id}", response_model=UptimeCheckOut)
async def api_console_change_check(
    slug: str, check_id: str, payload: CheckChange, checks: Checks = _Checks
) -> UptimeCheckOut:
    return await checks.change(slug, check_id, payload)


@router.post("/{slug}/uptime/{check_id}/move", response_model=UptimeCheckOut)
async def api_console_move_check(slug: str, check_id: str, checks: Checks = _Checks) -> UptimeCheckOut:
    """A check of no project comes into this one."""
    return await checks.move(slug, check_id)


@router.delete("/{slug}/uptime/{check_id}", status_code=204, response_class=Response)
async def api_console_delete_check(slug: str, check_id: str, checks: Checks = _Checks) -> Response:
    await checks.remove(slug, check_id)
    return Response(status_code=204)
