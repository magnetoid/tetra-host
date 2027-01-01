"""`/api/v1/console/projects/{slug}/dns`: the DNS of a project's domains.

A domain is in the project by itself when it opens one of its apps or holds its mail. Any other
domain whose DNS is kept in the panel can be put into a project by hand. The records are read and
changed through ``/api/v1/dns``.
"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_team_manager
from app.db import DB_SESSION
from app.models import TenantResource
from app.models.tenant_resource import PROVIDER_CLOUDFLARE, RESOURCE_TYPE_DNS_ZONE
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.dns.service import DnsService
from app.modules.dns.uses import RecordUses
from app.modules.domains import dns_lookup
from app.modules.domains.overview import DomainEntry, DomainsOverviewService, brings
from app.services.audit import record
from app.services.http import ProviderAPIError

NOT_FOUND = "Domain not found."

# Where a domain's DNS is kept. A place of our own would be one more.
Kept = Literal["cloudflare", "elsewhere", "unknown"]

router = APIRouter(prefix="/api/v1/console/projects", tags=["api"])


class ProjectDnsDomain(Out):
    """``by_hand``: put into the project by somebody, and not there because the project uses it."""

    name: str
    kept: Kept
    by_hand: bool


class DnsPlace(Out):
    """``name_servers`` are those to set where the domain was bought. ``name_servers_now`` are what
    the internet has, null when DNS didn't answer."""

    name: str
    kept: Kept
    active: bool
    name_servers: list[str]
    name_servers_now: list[str] | None


class ProjectDns(Out):
    """``unlinked`` are domains whose DNS is kept in the panel and that no project uses."""

    domains: list[ProjectDnsDomain]
    unlinked: list[str]
    open: DnsPlace | None


def _users(entry: DomainEntry, mail_projects: dict[str, str]) -> set[str]:
    """The projects whose apps the domain opens or whose mail is on it. One that has only a part of it,
    portal.shop.example, isn't shown the records of the rest. Of a domain that is kept elsewhere the
    panel has none, and says only where to go."""
    whole = entry.zone is None
    users = {h.service.project_slug for h in entry.hostnames if h.service and (whole or brings(h.hostname) == entry.name)}
    mail = {m.domain_name for m in entry.mail if whole or m.domain_name == entry.name}
    return users | {mail_projects[name] for name in mail & set(mail_projects)}


class ProjectDnsService:
    def __init__(self, console: ConsoleService, session: AsyncSession) -> None:
        self.console = console
        self.session = session
        self.team = console.team

    async def _zone_rows(self) -> tuple[dict[str, TenantResource], set[str]]:
        """The team's rows by zone id, and the zones of other teams. The platform's own team sees
        every zone, so theirs have to be left out."""
        rows = list(
            await self.session.scalars(
                select(TenantResource).where(
                    TenantResource.provider == PROVIDER_CLOUDFLARE,
                    TenantResource.resource_type == RESOURCE_TYPE_DNS_ZONE,
                )
            )
        )
        own = {r.external_id: r for r in rows if r.tenant_id == self.team}
        return own, {r.external_id for r in rows} - set(own)

    async def _mail_projects(self) -> dict[str, str]:
        return await RecordUses(self.console.request, self.session, self.team).mail_projects()

    async def _load(self) -> tuple[list[DomainEntry], bool]:
        overview = await DomainsOverviewService(self.console.request, self.session).load(self.team)
        silent = any(p.name == "Cloudflare" and p.status == "degraded" for p in overview.providers)
        return overview.domains, silent

    async def listing(self, slug: str, wanted: str | None) -> ProjectDns:
        await self.console.refresh_index()
        project = await self.console.find_project(slug)
        entries, silent = await self._load()
        rows, others = await self._zone_rows()
        mail_projects = await self._mail_projects()

        def kept(entry: DomainEntry) -> Kept:
            return "cloudflare" if entry.zone else "unknown" if silent else "elsewhere"

        domains, unlinked, found = [], [], {}
        for entry in entries:
            row = rows.get(entry.zone.id) if entry.zone else None
            users = _users(entry, mail_projects)
            linked = row is not None and row.project_id == project.id
            if slug in users or linked:
                domains.append(ProjectDnsDomain(name=entry.name, kept=kept(entry), by_hand=slug not in users))
                found[entry.name] = entry
            elif entry.zone and entry.zone.id not in others and not users and not (row and row.project_id):
                unlinked.append(entry.name)
        entry = found.get((wanted or "").lower()) or next(iter(found.values()), None)
        return ProjectDns(
            domains=domains, unlinked=unlinked, open=await self._place(entry, kept(entry)) if entry else None
        )

    async def _place(self, entry: DomainEntry, kept: Kept) -> DnsPlace:
        servers: list[str] = []
        if entry.zone:
            try:
                zones = await DnsService(self.console.request).client.list_zones()
            except ProviderAPIError:
                zones = []
            servers = next((z.name_servers for z in zones if z.id == entry.zone.id), [])
        now: list[str] | None
        try:
            now = sorted(line.rstrip(".").lower() for line in await dns_lookup.look_up("NS", entry.name))
        except dns_lookup.DnsSilent:
            now = None
        return DnsPlace(
            name=entry.name, kept=kept, active=bool(entry.zone and entry.zone.status == "active"),
            name_servers=servers, name_servers_now=now,
        )

    async def move(self, slug: str, name: str) -> None:
        project = await self.console.find_project(slug)
        entries, _ = await self._load()
        rows, others = await self._zone_rows()
        entry = next((e for e in entries if e.name == name.lower() and e.zone), None)
        if entry is None or entry.zone is None or entry.zone.id in others:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        row = rows.get(entry.zone.id)
        belongs_to = row.project_id if row else None
        users = _users(entry, await self._mail_projects())
        if belongs_to not in (None, project.id) or (belongs_to is None and users and slug not in users):
            raise HTTPException(status_code=409, detail="This domain belongs to another project.")
        if row is None:
            # A zone of the platform's own team from before the panel.
            row = TenantResource(
                tenant_id=self.team, provider=PROVIDER_CLOUDFLARE, resource_type=RESOURCE_TYPE_DNS_ZONE,
                external_id=entry.zone.id, display_name=entry.name,
            )
            self.session.add(row)
        row.project_id = project.id
        await self.session.flush()
        record(self.session, self.console.admin, "dns.project_add", f"{self.team}/{slug}", entry.name)

    async def let_go(self, slug: str, name: str) -> None:
        project = await self.console.find_project(slug)
        entries, _ = await self._load()
        rows, _ = await self._zone_rows()
        entry = next((e for e in entries if e.name == name.lower() and e.zone), None)
        row = rows.get(entry.zone.id) if entry and entry.zone else None
        if row is None or row.project_id != project.id:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        row.project_id = None
        await self.session.flush()
        record(self.session, self.console.admin, "dns.project_remove", f"{self.team}/{slug}", name.lower())


def get_project_dns(
    console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> ProjectDnsService:
    return ProjectDnsService(console, session)


@router.get("/{slug}/dns", response_model=ProjectDns)
async def api_console_dns(
    slug: str, domain: str | None = None, dns: ProjectDnsService = Depends(get_project_dns)
) -> ProjectDns:
    """The project's domains, and where the DNS of one of them is kept."""
    return await dns.listing(slug, domain)


@router.post("/{slug}/dns/{domain}/move", status_code=204, dependencies=[Depends(require_team_manager)])
async def api_console_move_dns(
    slug: str, domain: str, dns: ProjectDnsService = Depends(get_project_dns)
) -> Response:
    """Bring a domain that no project uses into this one."""
    await dns.move(slug, domain)
    return Response(status_code=204)


@router.delete("/{slug}/dns/{domain}", status_code=204, dependencies=[Depends(require_team_manager)])
async def api_console_let_dns_go(
    slug: str, domain: str, dns: ProjectDnsService = Depends(get_project_dns)
) -> Response:
    """Take a domain out of the project. Its records stay as they are."""
    await dns.let_go(slug, domain)
    return Response(status_code=204)
