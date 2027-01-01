"""The team's own pages in the console: what happened in it, and its name."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ColumnElement, and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import (
    AdminUser,
    Domain,
    Environment,
    ManagedDatabase,
    Tenant,
    WorkspaceApp,
    WorkspaceProject,
)
from app.models.audit import AuditEvent
from app.models.team import ROLE_PLATFORM_ADMIN, TEAM_MANAGERS
from app.modules.console import view
from app.modules.workspaces.service import WorkspaceError, WorkspaceService
from app.services.audit import record

LONGEST_PAGE = 200
# When colleagues sign in, and what they change about themselves, is for those who look after the team.
ONLY_FOR_OWNERS = ("auth.", "account.")
PLATFORM_STAFF = "Platform staff"


class TeamConsoleService:
    def __init__(self, session: AsyncSession, admin: AdminUser) -> None:
        self.session = session
        self.admin = admin
        self.team = admin.tenant_id or ""

    async def activity(
        self, *, limit: int = 50, before: datetime | None = None, action: str = "", project: str = ""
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
        if self.admin.role not in TEAM_MANAGERS:
            of_people = or_(*(AuditEvent.action.startswith(kind, autoescape=True) for kind in ONLY_FOR_OWNERS))
            own = or_(AuditEvent.actor_email == self.admin.email, AuditEvent.target == self.admin.email)
            query = query.where(or_(~of_people, own))
        if before is not None:
            query = query.where(AuditEvent.created_at < before)
        if action.strip():
            query = query.where(AuditEvent.action.startswith(action.strip(), autoescape=True))
        if project:
            query = query.where(await self._about_project(project))
        limit = max(1, min(limit, LONGEST_PAGE))
        rows = list(
            await self.session.scalars(query.order_by(AuditEvent.created_at.desc()).limit(limit + 1))
        )
        # An account isn't told how somebody of the platform signs in.
        hidden = set() if self.admin.role == ROLE_PLATFORM_ADMIN else set(await self.session.scalars(
            select(AdminUser.email).where(
                AdminUser.role == ROLE_PLATFORM_ADMIN, AdminUser.email.in_({e.actor_email for e in rows})
            )
        ))
        return view.ActivityOut(
            events=[
                view.EventOut(
                    id=e.id, actor=PLATFORM_STAFF if e.actor_email in hidden else e.actor_email, action=e.action, target=e.target,
                    details=e.details, at=e.created_at, through=e.through,
                )
                for e in rows[:limit]
            ],
            more=len(rows) > limit,
        )

    async def _about_project(self, slug: str) -> ColumnElement[bool]:
        """Events about the project, its environments, and the apps, databases and domains it has
        now. An event only names its target, so its kind says what that name is: an app and a
        project may be called the same."""
        project = await self.session.scalar(
            select(WorkspaceProject).where(
                WorkspaceProject.tenant_id == self.team, WorkspaceProject.slug == slug
            )
        )
        if project is None:
            raise WorkspaceError("Project not found.", 404)
        stacks = list(
            await self.session.scalars(
                select(WorkspaceApp.external_id)
                .join(Environment, Environment.id == WorkspaceApp.environment_id)
                .where(Environment.project_id == project.id, WorkspaceApp.tenant_id == self.team)
            )
        )
        databases = select(ManagedDatabase.name).where(
            ManagedDatabase.tenant_id == self.team, ManagedDatabase.project.in_(stacks)
        )
        hostnames = select(Domain.hostname).where(
            Domain.tenant_id == self.team, Domain.project.in_(stacks)
        )
        target = AuditEvent.target

        def kind(*names: str) -> ColumnElement[bool]:
            return or_(*(AuditEvent.action.startswith(f"{name}.", autoescape=True) for name in names))

        # An environment that was deleted is written with the project's id.
        itself = [f"{self.team}/{known}" for known in (project.slug, project.id)]
        return or_(
            and_(
                kind("project", "environment", "uptime", "cron", "storage", "ai", "dns", "mail"),
                or_(target.in_(itself), *(target.startswith(f"{t}/", autoescape=True) for t in itself)),
            ),
            and_(kind("app", "deploy", "deploy_hook", "preview", "import"), target.in_([*stacks, *(f"{self.team}/{s}" for s in stacks)])),
            and_(kind("database"), target.in_(databases)),
            and_(kind("domain"), target.in_(hostnames)),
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
