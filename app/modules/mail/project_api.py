"""`/api/v1/console/projects/{slug}/mail`: the mail domains that belong to a project.

All mail on a domain that opens one of the project's apps is in the project by itself. Mail on
any other domain of the team can be put into a project by hand. Mailboxes and forwarding follow
their domain, and are changed through ``/api/v1/mail``.
"""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_team_manager
from app.db import DB_SESSION
from app.models import Domain, Environment, TenantResource, WorkspaceApp
from app.models.domain import DOMAIN_VERIFIED
from app.models.tenant_resource import PROVIDER_MAILCOW, RESOURCE_TYPE_MAIL_DOMAIN
from app.modules.console.routes import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.domains.overview import registrable_guess
from app.modules.mail.api import SILENT
from app.modules.mail.service import MailService
from app.services.audit import record
from app.services.http import ProviderAPIError
from app.services.mailcow import MailcowDomain
from app.services.tenant_resources import TenantResourceFilter

NOT_FOUND = "Mail domain not found."

router = APIRouter(prefix="/api/v1/console/projects", tags=["api"])


class ProjectMailDomain(Out):
    """``kept_here``: its DNS is in the team's Cloudflare, so the panel can add records.
    ``by_hand``: put into the project by somebody, and not there because it opens an app."""

    name: str
    active: bool
    mailboxes: int
    aliases: int
    kept_here: bool
    by_hand: bool


class ProjectMail(Out):
    """``unlinked`` are the team's mail domains of no project. ``can_set_up``: domains that open
    the project's apps and have no mail yet."""

    domains: list[ProjectMailDomain]
    unlinked: list[ProjectMailDomain]
    can_set_up: list[str]


class ProjectMailService:
    def __init__(self, console: ConsoleService, session: AsyncSession) -> None:
        self.console = console
        self.session = session
        self.team = console.team
        self.mail = MailService(console.request)

    async def _all(self) -> list[MailcowDomain]:
        try:
            return await self.mail.client.list_domains(refresh=True)
        except ProviderAPIError as exc:
            raise HTTPException(status_code=503, detail=SILENT) from exc

    async def _teams(
        self, everything: list[MailcowDomain]
    ) -> tuple[list[MailcowDomain], dict[str, TenantResource]]:
        """The team's mail domains, and the rows that say which project each is in.

        The platform's own team sees all mail, so another team's is left out here."""
        rows = list(
            await self.session.scalars(
                select(TenantResource).where(
                    TenantResource.provider == PROVIDER_MAILCOW,
                    TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN,
                )
            )
        )
        own = {r.external_id: r for r in rows if r.tenant_id == self.team}
        others = {r.external_id for r in rows} - set(own)
        visible, _ = await TenantResourceFilter(self.session, self.team).filter_mail(everything, [])
        return [d for d in visible if d.domain_name not in others], own

    async def _kept_here(self, domain: str) -> bool:
        try:
            return await self.mail.teams_zone(self.session, self.team, domain) is not None
        except ProviderAPIError:
            return False

    async def _view(self, domain: MailcowDomain, by_hand: bool) -> ProjectMailDomain:
        return ProjectMailDomain(
            name=domain.domain_name, active=domain.active, mailboxes=domain.mailboxes,
            aliases=domain.aliases, kept_here=await self._kept_here(domain.domain_name),
            by_hand=by_hand,
        )

    async def _opening(self, project_id: str) -> tuple[set[str], set[str]]:
        """The domains that open the project's apps: www.shop.example is on shop.example. Also
        those of them where mail can be set up, which takes a zone or a proven address."""
        hostnames = await self.session.scalars(
            select(Domain.hostname).where(
                Domain.tenant_id == self.team,
                Domain.status == DOMAIN_VERIFIED,
                Domain.project.in_(
                    select(WorkspaceApp.external_id)
                    .join(Environment, Environment.id == WorkspaceApp.environment_id)
                    .where(Environment.project_id == project_id)
                ),
            )
        )
        domains, for_mail = set(), set()
        for hostname in hostnames:
            try:
                zone = await self.mail.teams_zone(self.session, self.team, hostname)
            except ProviderAPIError:
                zone = None
            domains.add(zone.name if zone else registrable_guess(hostname))
            # Mail is wanted on shop.example, not on www.shop.example.
            if zone or not hostname.startswith("www."):
                for_mail.add(zone.name if zone else hostname)
        return domains, for_mail

    async def listing(self, slug: str) -> ProjectMail:
        project = await self.console.find_project(slug)
        everything = await self._all()
        domains, rows = await self._teams(everything)
        opening, for_mail = await self._opening(project.id)
        here, unlinked = [], []
        for domain in domains:
            row = rows.get(domain.domain_name)
            belongs_to = row.project_id if row else None
            opens = any(f".{domain.domain_name}".endswith(f".{name}") for name in opening)
            if belongs_to == project.id:
                here.append(await self._view(domain, by_hand=not opens))
            elif belongs_to is None and opens:
                here.append(await self._view(domain, by_hand=False))
            elif belongs_to is None:
                unlinked.append(await self._view(domain, by_hand=False))
        return ProjectMail(
            domains=here, unlinked=unlinked,
            can_set_up=sorted(for_mail - {d.domain_name.lower() for d in everything}),
        )

    async def move(self, slug: str, name: str) -> ProjectMailDomain:
        project = await self.console.find_project(slug)
        domains, rows = await self._teams(await self._all())
        domain = next((d for d in domains if d.domain_name == name.lower()), None)
        if domain is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        row = rows.get(domain.domain_name)
        if row is None:
            # Mail of the platform's own team from before the panel.
            row = TenantResource(
                tenant_id=self.team, provider=PROVIDER_MAILCOW, resource_type=RESOURCE_TYPE_MAIL_DOMAIN,
                external_id=domain.domain_name, display_name=domain.domain_name,
            )
            self.session.add(row)
        if row.project_id not in (None, project.id):
            raise HTTPException(status_code=409, detail="This domain's mail belongs to another project.")
        row.project_id = project.id
        await self.session.flush()
        record(self.session, self.console.admin, "mail.project_add", f"{self.team}/{slug}", domain.domain_name)
        return await self._view(domain, by_hand=True)

    async def let_go(self, slug: str, name: str) -> None:
        project = await self.console.find_project(slug)
        row = await self.session.scalar(
            select(TenantResource).where(
                TenantResource.tenant_id == self.team,
                TenantResource.provider == PROVIDER_MAILCOW,
                TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN,
                TenantResource.external_id == name.lower(),
                TenantResource.project_id == project.id,
            )
        )
        if row is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        row.project_id = None
        await self.session.flush()
        record(self.session, self.console.admin, "mail.project_remove", f"{self.team}/{slug}", row.external_id)


def get_project_mail(
    console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> ProjectMailService:
    return ProjectMailService(console, session)


@router.get("/{slug}/mail", response_model=ProjectMail)
async def api_console_mail(
    slug: str, mail: ProjectMailService = Depends(get_project_mail)
) -> ProjectMail:
    return await mail.listing(slug)


@router.post(
    "/{slug}/mail/{domain}/move", response_model=ProjectMailDomain,
    dependencies=[Depends(require_team_manager)],
)
async def api_console_move_mail(
    slug: str, domain: str, mail: ProjectMailService = Depends(get_project_mail)
) -> ProjectMailDomain:
    """Bring a mail domain of no project into this one."""
    return await mail.move(slug, domain)


@router.delete("/{slug}/mail/{domain}", status_code=204, dependencies=[Depends(require_team_manager)])
async def api_console_let_mail_go(
    slug: str, domain: str, mail: ProjectMailService = Depends(get_project_mail)
) -> Response:
    """Take a mail domain out of the project. Its mailboxes and messages stay as they are."""
    await mail.let_go(slug, domain)
    return Response(status_code=204)
