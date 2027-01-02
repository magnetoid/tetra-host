"""What somebody who was given only some projects may ask for.

Asked by ``get_current_api_admin`` before every ``/api/v1`` endpoint. One that has no rule here is
closed to them, so a new endpoint shows nothing until somebody decides that it may. Everybody else
reaches everything in their account, as their role allows.

A rule lets them in. What the answer then says is the endpoint's work: it asks ``reach_of(request)``.
"""

from dataclasses import dataclass, field
from typing import Literal

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AdminUser,
    Deployment,
    Environment,
    ProjectAccess,
    TenantResource,
    WorkspaceApp,
    WorkspaceProject,
)
from app.models.admin import REACH_ALL
from app.models.reach import PROJECT_LOOK
from app.models.tenant_resource import PROVIDER_MAILCOW, RESOURCE_TYPE_MAIL_DOMAIN
from app.services.http import ProviderAPIError
from app.services.refusals import Refused

ONLY_GIVEN = "You can use only the projects you were given."


@dataclass(frozen=True)
class Access:
    """To one project."""

    slug: str
    look: bool
    mail: bool


@dataclass(frozen=True)
class Reach:
    everything: bool
    # By the project's id.
    projects: dict[str, Access] = field(default_factory=dict)
    # Those that are written down as being in a project whose mail they look after, in lower case.
    mail_domains: frozenset[str] = frozenset()

    def of(self, slug: str) -> Access | None:
        return next((a for a in self.projects.values() if a.slug == slug), None)

    def looks_at(self, project_id: str) -> bool:
        return self.everything or (project_id in self.projects and self.projects[project_id].look)

    def has_mail_of(self, domain: str) -> bool:
        return self.everything or domain.lower() in self.mail_domains


EVERYTHING = Reach(everything=True)

# What an answer says about one project: whether the person has all of it, or what they were given.
ProjectAccessName = Literal["all", "look", "mail", "look_and_mail"]


def access_name(reach: Reach, project_id: str) -> ProjectAccessName:
    """Asked only for a project that they have."""
    if reach.everything:
        return "all"
    access = reach.projects[project_id]
    if access.look and access.mail:
        return "look_and_mail"
    return "look" if access.look else "mail"

# own: their account with the panel. filtered: the answer leaves out the rest. look: a project that
# they look at. mail: one whose mail they look after. any: one of the two.
Need = Literal["own", "filtered", "look", "mail", "any"]
# Where the request says which project it is about. Without it, the service that reads the number of an
# alias or of held mail asks ``Reach.has_mail_of`` once it knows the domain.
Names = Literal["slug", "deployment_id", "domain", "username", "address", "query_domain", ""]


@dataclass(frozen=True)
class Rule:
    need: Need
    by: Names = ""


_OWN, _LOOK = Rule("own"), Rule("look", "slug")
_PROJECT = "/console/projects/{slug}"

RULES: dict[str, Rule] = {
    "GET /auth/me": _OWN,
    "POST /auth/logout": _OWN,
    "GET /meta/capabilities": _OWN,
    "PATCH /account": _OWN,
    "POST /account/password": _OWN,
    "PUT /account/photo": _OWN,
    "GET /account/2fa": _OWN,
    "POST /account/2fa/setup": _OWN,
    "POST /account/2fa/enable": _OWN,
    "POST /account/2fa/disable": _OWN,
    "GET /account/tokens": _OWN,
    "POST /account/tokens": _OWN,
    "DELETE /account/tokens/{token_id}": _OWN,
    "GET /console/ai-apps": _OWN,
    "POST /console/ai-apps": _OWN,
    "DELETE /console/ai-apps/{key_id}": _OWN,
    "GET /console/ai-apps/request": _OWN,
    "POST /console/ai-apps/approve": _OWN,
    "GET /console/projects": Rule("filtered"),
    f"GET {_PROJECT}": Rule("any", "slug"),
    f"GET {_PROJECT}/map": _LOOK,
    f"GET {_PROJECT}/apps/{{app}}": _LOOK,
    f"GET {_PROJECT}/deployments": _LOOK,
    f"GET {_PROJECT}/deployments/{{deployment_id}}": _LOOK,
    f"GET {_PROJECT}/logs": _LOOK,
    f"GET {_PROJECT}/volumes": _LOOK,
    f"GET {_PROJECT}/variables": _LOOK,
    f"GET {_PROJECT}/domains": _LOOK,
    f"GET {_PROJECT}/analytics": _LOOK,
    f"GET {_PROJECT}/analytics/report": _LOOK,
    f"GET {_PROJECT}/analytics/cloudflare": _LOOK,
    f"GET {_PROJECT}/cards/logs": _LOOK,
    f"GET {_PROJECT}/cards/visitors": _LOOK,
    f"GET {_PROJECT}/cards/uptime": _LOOK,
    f"GET {_PROJECT}/cards/usage": _LOOK,
    f"GET {_PROJECT}/cards/errors": _LOOK,
    "GET /deploys/{deployment_id}/logs/stream": Rule("look", "deployment_id"),
    f"GET {_PROJECT}/mail": Rule("mail", "slug"),
    "GET /mail/domains/{domain}": Rule("mail", "domain"),
    "GET /mail/domains/{domain}/backups": Rule("mail", "domain"),
    "POST /mail/mailboxes": Rule("mail"),
    "PATCH /mail/mailboxes/{username}": Rule("mail", "username"),
    "DELETE /mail/mailboxes/{username}": Rule("mail", "username"),
    "GET /mail/mailboxes/{username}/app-passwords": Rule("mail", "username"),
    "POST /mail/mailboxes/{username}/app-passwords": Rule("mail", "username"),
    "DELETE /mail/mailboxes/{username}/app-passwords/{app_passwd_id}": Rule("mail", "username"),
    "GET /mail/mailboxes/{address}/backups": Rule("mail", "address"),
    "POST /mail/mailboxes/{address}/restore": Rule("mail", "address"),
    "POST /mail/aliases": Rule("mail"),
    "DELETE /mail/aliases/{alias_id}": Rule("mail"),
    "GET /mail/quarantine": Rule("mail", "query_domain"),
    "POST /mail/quarantine/actions": Rule("mail"),
    "POST /mail/quarantine/delete": Rule("mail"),
}


def reach_of(request: Request) -> Reach:
    """Of whoever asks. Nobody is limited where ``ensure_may`` didn't run: the panel's own work."""
    return getattr(getattr(request, "state", None), "reach", EVERYTHING)


def is_limited(admin: AdminUser) -> bool:
    return admin.reach != REACH_ALL


async def read_reach(session: AsyncSession, admin: AdminUser) -> Reach:
    """As it is now."""
    if not is_limited(admin):
        return EVERYTHING
    given = (await session.execute(
        select(WorkspaceProject.id, WorkspaceProject.slug, ProjectAccess.project, ProjectAccess.mail)
        .join(ProjectAccess, ProjectAccess.project_id == WorkspaceProject.id)
        .where(ProjectAccess.person_id == admin.id, WorkspaceProject.tenant_id == admin.tenant_id)
    )).all()
    projects = {pid: Access(slug, look=what == PROJECT_LOOK, mail=bool(mail)) for pid, slug, what, mail in given}
    with_mail = [pid for pid, access in projects.items() if access.mail]
    domains = await session.scalars(
        select(TenantResource.external_id).where(
            TenantResource.tenant_id == admin.tenant_id,
            TenantResource.provider == PROVIDER_MAILCOW,
            TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN,
            TenantResource.project_id.in_(with_mail),
        )
    ) if with_mail else []
    return Reach(everything=False, projects=projects, mail_domains=frozenset(d.lower() for d in domains))


async def ensure_may(request: Request, session: AsyncSession, admin: AdminUser) -> None:
    reach = request.state.reach = await read_reach(session, admin)
    if reach.everything:
        return
    path = getattr(request.scope.get("route"), "path", "").removeprefix("/api/v1")
    rule = RULES.get(f"{request.method} {path}")
    if rule is None:
        raise HTTPException(403, ONLY_GIVEN)
    if rule.need in ("own", "filtered"):
        return
    if rule.need == "mail" and rule.by != "slug":
        _ensure_mail(request, reach, rule.by)
        return
    named = request.path_params[rule.by]
    access = reach.of(named) if rule.by == "slug" else await _of_deployment(session, reach, admin, named)
    if access is None or not (access.look or access.mail):
        raise Refused("Deployment not found." if rule.by == "deployment_id" else "Project not found.", 404)
    if (rule.need == "look" and not access.look) or (rule.need == "mail" and not access.mail):
        raise HTTPException(403, ONLY_GIVEN)


def domain_of(address: str) -> str:
    """Of one mail address. Empty for anything else, such as two addresses."""
    name, at, domain = address.partition("@")
    return domain.lower() if at and "@" not in domain else ""


def _ensure_mail(request: Request, reach: Reach, by: Names) -> None:
    if not any(access.mail for access in reach.projects.values()):
        raise HTTPException(403, ONLY_GIVEN)
    if by == "":
        return
    if by == "query_domain":
        domain = (request.query_params.get("domain") or "").strip()
    else:
        named = request.path_params[by].strip()
        domain = named if by == "domain" else domain_of(named)
    if not reach.has_mail_of(domain):
        what = "Mailbox not found." if by in ("username", "address") else "Mail domain not found."
        raise ProviderAPIError(service="Mailcow", message=what, status_code=404)


async def still_may_follow(session: AsyncSession, person_id: str, deployment_id: str) -> bool:
    """For a log that stays open: whether its person could open it now."""
    person = await session.get(AdminUser, person_id, populate_existing=True)
    if person is None or not person.is_active:
        return False
    reach = await read_reach(session, person)
    if reach.everything:
        return True
    access = await _of_deployment(session, reach, person, deployment_id)
    return access is not None and access.look


async def _of_deployment(
    session: AsyncSession, reach: Reach, admin: AdminUser, deployment_id: str
) -> Access | None:
    project_id = await session.scalar(
        select(Environment.project_id)
        .join(WorkspaceApp, WorkspaceApp.environment_id == Environment.id)
        .join(
            Deployment,
            (Deployment.project == WorkspaceApp.external_id) & (Deployment.tenant_id == WorkspaceApp.tenant_id),
        )
        .where(Deployment.id == deployment_id, Deployment.tenant_id == admin.tenant_id)
    )
    return reach.projects.get(project_id or "")
