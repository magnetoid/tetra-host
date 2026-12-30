"""A team's measured use over a period, put together for the Usage page.

``None`` always means that it isn't known. An app that stood still used nothing, which is 0.
"""

from collections import defaultdict
from datetime import datetime
from time import time

from sqlalchemy import BigInteger, cast, extract, func, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AiUsageEvent, AnalyticsSite, AppRequests, RemovedTraffic, UsageDay, UsageHour
from app.models.usage import ALL
from app.models.workspace import KIND_APP, WorkspaceApp
from app.modules.analytics.service import Span
from app.modules.console.view import Out
from app.modules.workspaces.service import WorkspaceService
from app.services.plugin_state import PluginStateService
from app.times import aware

PERIODS = ("24h", "7d", "30d")
_DAY = 86_400
# By then an app was measured at least once, in seconds.
_NEW = 600


class MemoryOut(Out):
    """Bytes: on average, the most at one moment, and the average of each hour or day."""

    average: int | None
    most: int | None
    by: list[int | None]


class CpuOut(Out):
    """Thousandths of a processor."""

    average: int | None
    by: list[int | None]


class DiskOut(Out):
    """Bytes. ``by`` is empty for a day, because the disk is measured once a day. ``missing``: how
    many of the services weren't measured yet."""

    now: int | None
    missing: int
    by: list[int | None]


class SumOut(Out):
    """Bytes of traffic, or millionths of a dollar."""

    total: int | None
    by: list[int | None]


class ServiceUseOut(Out):
    name: str
    ref: str
    kind: str
    environment: str
    memory: int | None
    memory_most: int | None
    cpu: int | None
    disk: int | None
    traffic: int | None


class ProjectUseOut(Out):
    slug: str
    name: str
    memory: int | None = None
    cpu: int | None = None
    disk: int | None = None
    traffic: int | None = None
    services: list[ServiceUseOut] = []


class UseSumOut(Out):
    """Unknown as soon as it isn't known of one of them: a sum of the rest would say too little."""

    memory: int | None
    cpu: int | None
    disk: int | None
    traffic: int | None


class UseCardOut(Out):
    services: list[ServiceUseOut]
    # ``None`` for a single service.
    total: UseSumOut | None


class RemovedUseOut(Out):
    """What was used by apps that are gone since."""

    memory: int | None
    cpu: int | None
    traffic: int | None


class MeasuredUseOut(Out):
    period: str
    dates: list[str]
    memory: MemoryOut
    cpu: CpuOut
    disk: DiskOut
    traffic: SumOut
    ai: SumOut
    projects: list[ProjectUseOut] = []
    removed: RemovedUseOut | None = None


def _moment(at: datetime) -> float:
    return aware(at).timestamp()


def _sum(values) -> int | None:
    known = [v for v in values if v is not None]
    return sum(known) if known else None


async def _disk(
    session: AsyncSession, team: str, span: Span, present: set[str]
) -> dict[str, list[int | None]]:
    """How large each stack was on each day of the span. A day without a measurement has the one
    before it, but nothing comes after the last one of an app that is gone."""
    last = (span.first + span.count - 1) * span.unit // _DAY
    first = min(span.start // _DAY, last - 6)
    rows = await session.execute(
        select(UsageDay.stack, UsageDay.at, UsageDay.disk)
        .where(UsageDay.tenant_id == team, UsageDay.at >= first, UsageDay.disk.is_not(None))
        .order_by(UsageDay.at)
    )
    found: dict[str, list[int | None]] = defaultdict(lambda: [None] * (last - first + 1))
    measured: dict[str, int] = {}
    for stack, day, size in rows:
        if day <= last:
            found[stack][day - first :] = [size] * (last - day + 1)
            measured[stack] = day
    for stack in found.keys() - present:
        found[stack][measured[stack] - first + 1 :] = [None] * (last - measured[stack])
    return found


async def measured_use(session: AsyncSession, team: str, period: str) -> MeasuredUseOut:
    span = Span.of(period if period in PERIODS else "7d")
    names, ends = span.names(), span.first + span.count
    unknown: list[int | None] = [None] * span.count

    # Memory and processor.
    table = UsageDay if span.unit == _DAY else UsageHour
    rows = (
        await session.scalars(
            select(table).where(table.tenant_id == team, table.at >= span.first, table.at < ends)
        )
    ).all()
    rounds = {row.at: row for row in rows if row.stack == ALL and row.samples}
    samples = sum(row.samples for row in rounds.values())
    cpu: dict[str, int] = defaultdict(int)
    memory: dict[str, int] = defaultdict(int)
    most: dict[str, int] = defaultdict(int)
    own: dict[tuple[str, int], int] = {}
    first_seen: dict[str, int] = {}
    for row in rows:
        cpu[row.stack] += row.cpu
        memory[row.stack] += row.memory
        most[row.stack] = max(most[row.stack], row.memory_most)
        if row.samples:
            own[row.stack, row.at] = row.samples
            first_seen[row.stack] = min(first_seen.get(row.stack, row.at), row.at)
    # Hours aren't kept as long as days, and a day can have begun before the first hour that is asked for.
    ran_before = set(await session.scalars(union(
        select(table.stack).where(table.tenant_id == team, table.samples > 0, table.at < span.first),
        select(UsageDay.stack).where(UsageDay.tenant_id == team, UsageDay.samples > 0, UsageDay.at < span.start // _DAY),
    )))

    def average(sums: dict[str, int], stack: str, of: int = samples) -> int | None:
        return round(sums.get(stack, 0) / (of or 1)) if samples else None

    def rounds_since(stack: str) -> int:
        """The team's rounds since the service first ran. Before that it didn't stand still: it wasn't
        there. In its first hour or day only its own count, because the others can be from before it."""
        began = first_seen.get(stack)
        if began is None or stack in ran_before:
            return samples
        return own[stack, began] + sum(row.samples for at, row in rounds.items() if at > began)

    # Traffic, which the router's log says.
    rows_of_sites = select(AnalyticsSite.id, AnalyticsSite.project).where(AnalyticsSite.tenant_id == team)
    sites = {site: stack for site, stack in await session.execute(rows_of_sites)}
    counted = {
        sites[site]
        for site in await session.scalars(
            select(AppRequests.site_id).where(AppRequests.site_id.in_(sites)).distinct()
        )
    }
    of_removed = RemovedTraffic.tenant_id == team
    traffic_known = bool(counted) or await session.scalar(select(RemovedTraffic.hour).where(of_removed).limit(1)) is not None
    plugins = PluginStateService(session, get_settings())
    if not await plugins.is_on("analytics", team):
        counted, traffic_known = set(), False
    traffic = dict.fromkeys(counted, 0)
    traffic_by = [0] * span.count
    when = AppRequests.hour // (span.unit // 3600)
    for site, at, size in await session.execute(
        select(AppRequests.site_id, when, func.sum(AppRequests.bytes))
        .where(AppRequests.site_id.in_(sites), AppRequests.hour >= span.start // 3600)
        .group_by(AppRequests.site_id, when)
    ):
        if at < ends and sites[site] in counted:
            traffic[sites[site]] += int(size)
            traffic_by[at - span.first] += int(size)
    removed_traffic = 0
    if traffic_known:
        when = RemovedTraffic.hour // (span.unit // 3600)
        for at, size in await session.execute(
            select(when, func.sum(RemovedTraffic.bytes))
            .where(of_removed, RemovedTraffic.hour >= span.start // 3600).group_by(when)
        ):
            if at < ends:
                removed_traffic += int(size)
                traffic_by[at - span.first] += int(size)

    # AI, as it was charged.
    ai_by: list[int] | None = None
    if await plugins.is_on("ai", team):
        ai_by = [0] * span.count
        second = cast(func.floor(extract("epoch", AiUsageEvent.created_at) / span.unit), BigInteger)
        for at, charged in await session.execute(
            select(second, func.sum(AiUsageEvent.billed_micro_usd))
            .where(AiUsageEvent.tenant_id == team).group_by(second).having(second >= span.first)
        ):
            if at < ends:
                ai_by[at - span.first] += int(charged)

    # By project.
    listed = await WorkspaceService(session).list_apps(tenant_id=team)
    present = {row.app.external_id for row in listed}
    disk = await _disk(session, team, span, present)
    projects: dict[str, ProjectUseOut] = {}
    for row in listed:
        stack = row.app.external_id
        # One that was added since the last round isn't known yet, unlike one that stands still.
        known = stack in memory or _moment(row.app.created_at) < time() - _NEW
        since = rounds_since(stack)
        project = projects.setdefault(row.project.id, ProjectUseOut(slug=row.project.slug, name=row.project.name))
        project.services.append(ServiceUseOut(
            name=row.app.name, ref=stack, kind=row.app.kind, environment=row.environment.name,
            memory=average(memory, stack, since) if known else None,
            memory_most=most.get(stack, 0) if samples and known else None,
            cpu=average(cpu, stack, since) if known else None, disk=disk[stack][-1] if stack in disk else None,
            traffic=traffic.get(stack) if row.app.kind == KIND_APP else None,
        ))
    for project in projects.values():
        for what in ("memory", "cpu", "disk", "traffic"):
            setattr(project, what, _sum(getattr(s, what) for s in project.services))
        project.services.sort(key=lambda s: -(s.memory or 0))
    services = [s for p in projects.values() for s in p.services]

    gone = {stack for stack in memory if stack not in present and stack != ALL}
    left = [size for stack, size in traffic.items() if stack not in present]
    gone_traffic = _sum(size for size in (*left, removed_traffic) if size)
    removed = None
    if gone or gone_traffic:
        removed = RemovedUseOut(
            memory=_sum(average(memory, s) for s in gone), cpu=_sum(average(cpu, s) for s in gone),
            traffic=gone_traffic,
        )
    return MeasuredUseOut(
        period=span.period, dates=names,
        memory=MemoryOut(
            average=average(memory, ALL), most=most[ALL] if samples else None,
            by=[round(rounds[at].memory / rounds[at].samples) if at in rounds else None
                for at in range(span.first, ends)],
        ),
        cpu=CpuOut(
            average=average(cpu, ALL),
            by=[round(rounds[at].cpu / rounds[at].samples) if at in rounds else None
                for at in range(span.first, ends)],
        ),
        disk=DiskOut(
            now=_sum(s.disk for s in services), missing=sum(s.disk is None for s in services),
            by=[_sum(day) for day in zip(*disk.values(), strict=True)] or unknown if span.unit == _DAY else [],
        ),
        traffic=SumOut(total=sum(traffic_by), by=traffic_by) if traffic_known else SumOut(total=None, by=unknown),
        ai=SumOut(total=sum(ai_by), by=ai_by) if ai_by is not None else SumOut(total=None, by=unknown),
        projects=sorted(projects.values(), key=lambda p: -(p.memory or 0)), removed=removed,
    )


async def use_of(session: AsyncSession, team: str, services: list[WorkspaceApp]) -> UseCardOut:
    """What these services of a team used in the last 24 hours, in their order."""
    measured = {s.ref: s for p in (await measured_use(session, team, "24h")).projects for s in p.services}
    found = [measured[s.external_id] for s in services if s.external_id in measured]

    def total(what: str, of: list[ServiceUseOut]) -> int | None:
        used = [getattr(s, what) for s in of]
        return sum(used) if used and None not in used else None

    apps = [s for s in found if s.kind == KIND_APP]
    return UseCardOut(services=found, total=UseSumOut(
        memory=total("memory", found), cpu=total("cpu", found), disk=total("disk", found), traffic=total("traffic", apps),
    ) if len(found) > 1 else None)
