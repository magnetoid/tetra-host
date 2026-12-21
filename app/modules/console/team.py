"""The team's own pages in the console: what happened in it, and its name."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import AdminUser, Tenant
from app.models.audit import AuditEvent
from app.models.team import ROLE_PLATFORM_ADMIN
from app.modules.console import view
from app.modules.workspaces.service import WorkspaceError, WorkspaceService
from app.services.audit import record

LONGEST_PAGE = 200


class TeamConsoleService:
    def __init__(self, session: AsyncSession, admin: AdminUser) -> None:
        self.session = session
        self.admin = admin
        self.team = admin.tenant_id or ""

    async def activity(
        self, *, limit: int = 50, before: datetime | None = None, action: str = ""
    ) -> view.ActivityOut:
        """Newest first. An event is the team's when it says so, or, for writers that leave the team
        out, when one of its people made it.

        Platform staff work for every team, and the shared ``record`` files their work under their
        own team whichever team it was for. So their events without a team are never the team's,
        and those filed under their own team are shown only to other staff.
        """
        staff = aliased(AdminUser)
        people = select(AdminUser.email).where(
            AdminUser.tenant_id == self.team, AdminUser.role != ROLE_PLATFORM_ADMIN
        )
        theirs = AuditEvent.tenant_id == self.team
        if self.admin.role != ROLE_PLATFORM_ADMIN:
            staff_at_home = exists().where(
                staff.email == AuditEvent.actor_email,
                staff.role == ROLE_PLATFORM_ADMIN,
                staff.tenant_id == AuditEvent.tenant_id,
            )
            theirs = and_(theirs, ~staff_at_home)
        query = select(AuditEvent).where(
            or_(theirs, and_(AuditEvent.tenant_id.is_(None), AuditEvent.actor_email.in_(people)))
        )
        if before is not None:
            query = query.where(AuditEvent.created_at < before)
        if action.strip():
            query = query.where(AuditEvent.action.startswith(action.strip(), autoescape=True))
        limit = max(1, min(limit, LONGEST_PAGE))
        rows = list(
            await self.session.scalars(query.order_by(AuditEvent.created_at.desc()).limit(limit + 1))
        )
        return view.ActivityOut(
            events=[
                view.EventOut(
                    id=e.id, actor=e.actor_email, action=e.action, target=e.target,
                    details=e.details, at=e.created_at,
                )
                for e in rows[:limit]
            ],
            more=len(rows) > limit,
        )

    async def about(self) -> view.TeamOut:
        tenant = await self._tenant()
        return view.TeamOut(name=tenant.name, slug=tenant.slug)

    async def rename(self, name: str) -> view.TeamOut:
        WorkspaceService.ensure_can_write(self.admin)
        name = " ".join(name.split())
        if not name or len(name) > 120:
            raise WorkspaceError("Enter a name of at most 120 characters.", 422)
        tenant = await self._tenant()
        if name != tenant.name:
            record(self.session, self.admin, "team.rename", tenant.slug, f"{tenant.name} → {name}")
            tenant.name = name
        await self.session.commit()
        return view.TeamOut(name=tenant.name, slug=tenant.slug)

    async def _tenant(self) -> Tenant:
        tenant = await self.session.get(Tenant, self.team) if self.team else None
        if tenant is None:
            raise WorkspaceError("You aren't in a team.", 404)
        return tenant
