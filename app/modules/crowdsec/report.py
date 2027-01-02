"""What people see of attacks. A team sees those on its own apps, a platform admin those on the whole server."""

import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AdminUser,
    Attack,
    AttackWatch,
    Environment,
    Tenant,
    WorkspaceApp,
    WorkspaceProject,
)
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.modules.analytics.service import Span
from app.modules.crowdsec.schemas import (
    AskedOut,
    AttackOut,
    AttacksOut,
    FromAddressAttackOut,
    FromAddressOut,
    PointOut,
    ProjectAttacksOut,
    State,
    SummaryOut,
    TargetOut,
    TriedOut,
    WatchOut,
)
from app.modules.crowdsec.words import in_words
from app.services.refusals import Refused
from app.times import aware

PAGE = 50
_TARGETS = 10
# Without an answer for so long it doesn't watch any more.
_SILENT = timedelta(minutes=5)
_STARTS = timedelta(minutes=10)


def watch_state(row: AttackWatch | None, now: datetime) -> State:
    if row is None or not row.wanted:
        return "off"
    if row.seen_at is not None:
        return "watching" if now - aware(row.seen_at) < _SILENT else "stopped"
    return "starting" if row.wanted_at is None or now - aware(row.wanted_at) < _STARTS else "stopped"


def _when(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


class AttackReport:
    def __init__(self, session: AsyncSession, admin: AdminUser) -> None:
        self.session = session
        self.team = admin.tenant_id or ""
        self.whole_server = admin.role == ROLE_PLATFORM_ADMIN

    def _seen(self, *, own: bool = False) -> list[ColumnElement[bool]]:
        """What this person may see. Everything that is asked about attacks goes through here."""
        return [] if self.whole_server and not own else [Attack.tenant_id == self.team, Attack.tenant_id != ""]

    async def _stacks_of(self, project: str) -> list[str]:
        """Of a project of the own team."""
        found = await self.session.scalar(select(WorkspaceProject.id).where(
            WorkspaceProject.tenant_id == self.team, WorkspaceProject.slug == project
        ))
        if found is None:
            raise Refused("Project not found.", 404)
        return list(await self.session.scalars(
            select(WorkspaceApp.external_id).join(Environment, Environment.id == WorkspaceApp.environment_id)
            .where(Environment.project_id == found)
        ))

    async def _targets(self, aimed: Iterable[tuple[str, str, str]]) -> dict[tuple[str, str, str], TargetOut]:
        """By team, stack and host."""
        aimed = set(aimed)
        stacks = {stack for _, stack, _ in aimed if stack}
        names: dict[tuple[str, str], tuple[str, str, str]] = {}
        if stacks:
            rows = await self.session.execute(
                select(
                    WorkspaceApp.tenant_id, WorkspaceApp.external_id, WorkspaceProject.slug, WorkspaceProject.name,
                    WorkspaceApp.name,
                )
                .join(Environment, Environment.id == WorkspaceApp.environment_id)
                .join(WorkspaceProject, WorkspaceProject.id == Environment.project_id)
                .where(WorkspaceApp.external_id.in_(stacks))
            )
            names = {(team, stack): (slug, name, app) for team, stack, slug, name, app in rows}
        accounts: dict[str, str] = {}
        if self.whole_server:
            rows = await self.session.execute(
                select(Tenant.id, Tenant.name).where(Tenant.id.in_({team for team, _, _ in aimed if team}))
            )
            accounts = {team: name for team, name in rows}
        made = {}
        for team, stack, host in aimed:
            slug, name, app = names.get((team, stack), ("", "", stack))
            # Only a project of the own team has a page here.
            made[team, stack, host] = TargetOut(
                project=slug if team == self.team else "", project_name=name, app=app, host=host,
                account=accounts.get(team, ""), attacks=0,
            )
        return made

    async def summary(self, period: str, project: str, now: datetime) -> SummaryOut:
        span = Span.of(period)
        begins = span.first * span.unit
        # A project is always one of the own team, for a platform admin too.
        anytime = self._seen(own=bool(project))
        if project:
            anytime.append(Attack.project.in_(await self._stacks_of(project)))
        where = [*anytime, Attack.at >= begins]

        bucket = (Attack.at // span.unit).label("bucket")
        points: Counter[int] = Counter()
        tried: Counter[str] = Counter()
        aimed: Counter[tuple[str, str, str]] = Counter()
        for at, kind, team, stack, host, count in await self.session.execute(
            select(bucket, Attack.kind, Attack.tenant_id, Attack.project, Attack.host, func.count())
            .where(*where).group_by("bucket", Attack.kind, Attack.tenant_id, Attack.project, Attack.host)
        ):
            points[int(at)] += count
            tried[in_words(kind)] += count
            aimed[team, stack, host] += count
        total = points.total()
        addresses = await self.session.scalar(
            select(func.count(Attack.address.distinct())).where(*where)
        ) or 0
        targets = await self._targets(aimed)
        most = [targets[key].model_copy(update={"attacks": count}) for key, count in aimed.most_common(_TARGETS)]
        return SummaryOut(
            watch=await self._watch(now), period=period, whole_server=self.whole_server and not project,
            ever=total > 0 or await self.session.scalar(select(Attack.id).where(*anytime).limit(1)) is not None,
            attacks=total, addresses=addresses, apps=len({(t, s) for t, s, _ in aimed if s}),
            points=[
                PointOut(date=name, attacks=points[span.first + i]) for i, name in enumerate(span.names())
            ],
            targets=most, tried=[TriedOut(label=label, attacks=count) for label, count in tried.most_common()],
            by_project={} if project else await self._by_project(span, begins),
        )

    async def _by_project(self, span: Span, begins: int) -> dict[str, ProjectAttacksOut]:
        bucket = (Attack.at // span.unit).label("bucket")
        by: dict[str, list[int]] = defaultdict(lambda: [0] * span.count)
        rows = await self.session.execute(
            select(WorkspaceProject.slug, bucket, func.count())
            .select_from(Attack)
            .join(WorkspaceApp, (WorkspaceApp.external_id == Attack.project) & (WorkspaceApp.tenant_id == Attack.tenant_id))
            .join(Environment, Environment.id == WorkspaceApp.environment_id)
            .join(WorkspaceProject, WorkspaceProject.id == Environment.project_id)
            .where(*self._seen(own=True), Attack.at >= begins).group_by(WorkspaceProject.slug, "bucket")
        )
        for slug, at, count in rows:
            place = int(at) - span.first
            if 0 <= place < span.count:
                by[slug][place] += count
        return {slug: ProjectAttacksOut(attacks=sum(line), by=line) for slug, line in by.items()}

    async def _watch(self, now: datetime) -> WatchOut:
        row = await self.session.get(AttackWatch, 1)
        return WatchOut(
            state=watch_state(row, now), seen_at=aware(row.seen_at) if row is not None and row.seen_at else None
        )

    async def attacks(self, *, period: str, project: str, tried: str, search: str, page: int) -> AttacksOut:
        span = Span.of(period)
        where = [*self._seen(own=bool(project)), Attack.at >= span.first * span.unit]
        if project:
            where.append(Attack.project.in_(await self._stacks_of(project)))
        kinds = list(await self.session.scalars(select(Attack.kind).where(*where).distinct()))
        if tried:
            where.append(Attack.kind.in_([kind for kind in kinds if in_words(kind) == tried]))
        if search := search.strip().lower():
            where.append(or_(
                Attack.address.startswith(search, autoescape=True), Attack.host.contains(search, autoescape=True)
            ))
        total = await self.session.scalar(select(func.count()).select_from(Attack).where(*where)) or 0
        pages = max(1, -(-total // PAGE))
        page = min(page, pages)
        rows = (await self.session.scalars(
            select(Attack).where(*where).order_by(Attack.at.desc(), Attack.id.desc())
            .offset((page - 1) * PAGE).limit(PAGE)
        )).all()
        targets = await self._targets((r.tenant_id, r.project, r.host) for r in rows)
        return AttacksOut(
            attacks=[AttackOut(**self._about(row, targets)) for row in rows], total=total, page=page, pages=pages,
            tried=sorted({in_words(kind) for kind in kinds}),
        )

    @staticmethod
    def _about(row: Attack, targets: dict[tuple[str, str, str], TargetOut]) -> dict:
        return {
            "id": row.id, "address": row.address, "country": row.country, "tried": in_words(row.kind),
            "target": targets[row.tenant_id, row.project, row.host], "requests": row.requests,
            "began_at": _when(row.began_at), "at": _when(row.at),
        }

    async def from_address(self, address: str) -> FromAddressOut:
        try:
            address = str(ip_address(address))
        except ValueError:
            raise Refused("That isn't an IP address.", 400) from None
        where = [*self._seen(), Attack.address == address]
        total, first, last = (await self.session.execute(
            select(func.count(), func.min(Attack.began_at), func.max(Attack.at)).where(*where)
        )).one()
        if not total:
            # Also when it attacked only others. Nobody learns of that here.
            raise Refused("Nothing was seen from this address.", 404)
        rows = (await self.session.scalars(
            select(Attack).where(*where).order_by(Attack.at.desc(), Attack.id.desc()).limit(PAGE)
        )).all()
        targets = await self._targets((r.tenant_id, r.project, r.host) for r in rows)
        return FromAddressOut(
            address=address, country=rows[0].country, total=total, first_at=_when(first), last_at=_when(last),
            attacks=[
                FromAddressAttackOut(**self._about(row, targets), asked=[
                    AskedOut(method=method, path=path, status=status) for method, path, status in json.loads(row.asked)
                ])
                for row in rows
            ],
        )
