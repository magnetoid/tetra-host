"""Giving a member only some projects, or the mail of some. What that opens is in ``app/services/reach.py``."""

import json
from urllib.parse import urlsplit

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AdminUser,
    DeployHook,
    Domain,
    Environment,
    NotificationChannel,
    ProjectAccess,
    TenantInvite,
    TenantResource,
    WorkspaceApp,
    WorkspaceProject,
)
from app.models.domain import DOMAIN_VERIFIED
from app.models.reach import PROJECT_LOOK
from app.models.team import ROLE_MEMBER
from app.models.tenant_resource import PROVIDER_MAILCOW, RESOURCE_TYPE_MAIL_DOMAIN
from app.modules.domains.overview import brings
from app.modules.team.service import TeamError, TeamService, one_at_a_time
from app.services.project_links import ProjectNotFound
from app.services.reach import is_limited
from app.services.reach_given import read_kept, set_reach, stop_notices_of, stop_pushes_of

ONLY_MEMBERS = "Admins and owners reach everything."
NO_MAIL_DOMAIN = "Put the mail domain into the project first."


class ProjectReachIn(BaseModel):
    project: str = Field(..., max_length=120)
    look: bool = False
    mail: bool = False


class ReachIn(BaseModel):
    everything: bool
    # Mailboxes and forwarding of the whole account. Counts only together with ``everything``.
    looks_after_mail: bool = False
    projects: list[ProjectReachIn] = Field(default_factory=list, max_length=500)


class ProjectReachOut(ProjectReachIn):
    name: str


class ReachOut(BaseModel):
    everything: bool
    looks_after_mail: bool = False
    projects: list[ProjectReachOut] = []


class ProjectToGive(BaseModel):
    project: str
    name: str
    # The mail domains that go with it when its mail is given.
    mail: list[str]


class LeftOver(BaseModel):
    """Of somebody who is limited now: what they had set up, and what somebody did before the panel kept who."""

    # Apps that a push no longer deploys.
    pushes_off: list[str] = []
    # Those that a push goes on deploying.
    pushes_unknown: list[str] = []
    # Notices, which tell of every project: stopped, and going on.
    notices_off: list[str] = []
    notices_unknown: list[str] = []


class TeamReach:
    def __init__(self, session: AsyncSession, tenant_id: str) -> None:
        self.session = session
        self.tenant_id = tenant_id
        # Mail domains that giving their project's mail wrote down as its own: the project and the domain.
        self.written_down: list[tuple[str, str]] = []

    async def to_give(self) -> list[ProjectToGive]:
        """Every project of the account."""
        projects = await self.session.scalars(
            select(WorkspaceProject).where(WorkspaceProject.tenant_id == self.tenant_id)
        )
        mail = await self._mail_by_project()
        return sorted(
            (ProjectToGive(project=p.slug, name=p.name, mail=sorted(row.external_id for row in mail.get(p.id, []))) for p in projects),
            key=lambda p: p.name.lower(),
        )

    async def _mail_by_project(self) -> dict[str, list[TenantResource]]:
        """The mail domains that are written down as a project's, and those that are in one by themselves:
        they are on an address of its apps, and on no other project's."""
        rows = (await self.session.scalars(
            select(TenantResource).where(
                TenantResource.tenant_id == self.tenant_id, TenantResource.provider == PROVIDER_MAILCOW,
                TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN,
            )
        )).all()
        opened = (await self.session.execute(
            select(Domain.hostname, Environment.project_id)
            .join(WorkspaceApp, WorkspaceApp.external_id == Domain.project)
            .join(Environment, Environment.id == WorkspaceApp.environment_id)
            .where(
                Domain.tenant_id == self.tenant_id, Domain.status == DOMAIN_VERIFIED,
                WorkspaceApp.tenant_id == self.tenant_id,
            )
        )).tuples().all()
        found: dict[str, list[TenantResource]] = {}
        for row in rows:
            on = {project for host, project in opened if f".{row.external_id.lower()}".endswith(f".{brings(host)}")}
            below = {project for host, project in opened if f".{brings(host)}".endswith(f".{row.external_id.lower()}")}
            # Another project on an address below it may have the mail too: an owner says whose it is.
            project_id = row.project_id or (on.pop() if len(on) == 1 and not below - on else None)
            if project_id:
                found.setdefault(project_id, []).append(row)
        return found

    # ── What they have ────────────────────────────────────────────────────

    async def of(self, members: list[AdminUser]) -> dict[str, ReachOut]:
        """By the person's id."""
        rows = (await self.session.execute(
            select(ProjectAccess, WorkspaceProject)
            .join(WorkspaceProject, WorkspaceProject.id == ProjectAccess.project_id)
            .where(ProjectAccess.tenant_id == self.tenant_id, WorkspaceProject.tenant_id == self.tenant_id)
            .order_by(WorkspaceProject.name)
        )).all()
        given: dict[str, list[ProjectReachOut]] = {}
        for access, project in rows:
            given.setdefault(access.person_id, []).append(ProjectReachOut(
                project=project.slug, name=project.name, look=access.project == PROJECT_LOOK, mail=access.mail
            ))
        return {
            m.id: ReachOut(everything=False, projects=given.get(m.id, [])) if is_limited(m)
            else ReachOut(everything=True, looks_after_mail=m.looks_after_mail)
            for m in members
        }

    async def invited(self, invites: list[TenantInvite]) -> dict[str, ReachOut]:
        """What each invitation will give, by its id. Without the projects that are gone since."""
        projects = {p.id: p for p in await self.session.scalars(
            select(WorkspaceProject).where(WorkspaceProject.tenant_id == self.tenant_id)
        )}
        said = {}
        for invite in invites:
            kept = read_kept(invite.reach)
            said[invite.id] = ReachOut(
                everything=kept["everything"], looks_after_mail=kept["looks_after_mail"],
                projects=sorted(
                    (
                        ProjectReachOut(project=projects[pid].slug, name=projects[pid].name, look=look, mail=mail)
                        for pid, look, mail in kept["projects"] if pid in projects
                    ),
                    key=lambda p: p.name.lower(),
                ),
            )
        return said

    # ── Giving it ─────────────────────────────────────────────────────────

    async def to_keep(self, role: str, reach: ReachIn) -> str:
        """For an invitation: checked now, as JSON, with the projects by their ids."""
        if reach.everything and not reach.looks_after_mail:
            return ""
        if role != ROLE_MEMBER:
            raise TeamError(ONLY_MEMBERS, 409)
        return json.dumps({
            "everything": reach.everything, "looks_after_mail": reach.everything and reach.looks_after_mail,
            "projects": [] if reach.everything else await self._checked(reach),
        })

    async def give(self, member_id: str, reach: ReachIn) -> tuple[AdminUser, LeftOver]:
        """The person, and what came to light of the things that somebody sets up and that go on by themselves."""
        await one_at_a_time(self.session, self.tenant_id)
        person = await TeamService(self.session).member(self.tenant_id, member_id)
        if not person.is_active:
            raise TeamError("Member not found.", status_code=404)
        if person.role != ROLE_MEMBER:
            raise TeamError(ONLY_MEMBERS, 409)
        await set_reach(
            self.session, person, everything=reach.everything,
            looks_after_mail=reach.looks_after_mail, projects=[] if reach.everything else await self._checked(reach),
        )
        if reach.everything:
            return person, LeftOver()
        return person, LeftOver(
            pushes_off=await stop_pushes_of(self.session, person),
            pushes_unknown=await self._pushes_of_nobody(),
            notices_off=sorted(map(_named, await stop_notices_of(self.session, person))),
            notices_unknown=sorted(map(_named, await self._notices_of_nobody())),
        )

    async def _checked(self, reach: ReachIn) -> list[tuple[str, bool, bool]]:
        ids = dict((await self.session.execute(
            select(WorkspaceProject.slug, WorkspaceProject.id).where(WorkspaceProject.tenant_id == self.tenant_id)
        )).tuples().all())
        mail = await self._mail_by_project()
        # The last one counts when a project is named twice.
        wanted = {p.project: p for p in reach.projects if p.look or p.mail}
        for slug, p in wanted.items():
            if slug not in ids:
                raise ProjectNotFound
            if not p.mail:
                continue
            if ids[slug] not in mail:
                raise TeamError(NO_MAIL_DOMAIN, 409)
            for row in mail[ids[slug]]:
                # An address that the app gets later must not change whose mail somebody reaches.
                if row.project_id is None:
                    row.project_id = ids[slug]
                    self.written_down.append((slug, row.external_id))
        return [(ids[slug], p.look, p.mail) for slug, p in wanted.items()]

    async def _pushes_of_nobody(self) -> list[str]:
        apps = await self.session.scalars(select(DeployHook.project).where(
            DeployHook.tenant_id == self.tenant_id, DeployHook.created_by.is_(None), DeployHook.enabled.is_(True)
        ))
        return sorted(set(apps.all()))

    async def _notices_of_nobody(self) -> list[NotificationChannel]:
        return list((await self.session.scalars(select(NotificationChannel).where(
            NotificationChannel.tenant_id == self.tenant_id, NotificationChannel.created_by.is_(None),
            NotificationChannel.enabled.is_(True),
        ))).all())


def _named(channel: NotificationChannel) -> str:
    """By its host without a name. The rest of the address is often a key."""
    return channel.name or urlsplit(channel.url).hostname or "without a name"


def in_words(reach: ReachOut) -> str:
    """For the audit log."""
    if reach.everything:
        return "everything, and its mail" if reach.looks_after_mail else "everything"
    given = (f"{p.name}: {', '.join(w for w, has in (('look', p.look), ('mail', p.mail)) if has)}" for p in reach.projects)
    return "; ".join(given) or "no projects"
