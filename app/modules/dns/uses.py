"""What each DNS record is for, and which page of the console manages it."""

from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import quote, urlencode

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import TenantResource, WorkspaceProject
from app.models.tenant_resource import PROVIDER_MAILCOW, RESOURCE_TYPE_MAIL_DOMAIN
from app.models.workspace import ENV_PRODUCTION
from app.modules.domains.overview import DomainEntry, DomainsOverviewService, ServiceRef, brings
from app.modules.workspaces.service import WorkspaceService
from app.services.cloudflare import CloudflareDNSRecord

_LEADS = frozenset({"A", "AAAA", "CNAME"})
# In front of a domain's name, what mail programs and other mail servers ask for.
_FOR_MAIL = ("_dmarc", "autodiscover", "autoconfig", "mta-sts", "_mta-sts", "_smtp._tls")
_MAIL_SERVICES = ("_imap", "_imaps", "_pop3", "_pop3s", "_submission", "_submissions", "_autodiscover", "_sieve")


@dataclass(frozen=True, slots=True)
class Use:
    kind: str  # app | mail | proof
    label: str
    path: str = ""


@dataclass(frozen=True, slots=True)
class Opens:
    """An address that opens an app."""

    hostname: str
    stack: str
    service: ServiceRef | None


def _app_path(opens: Opens) -> str:
    service = opens.service
    if service is None:
        return ""
    env = "" if service.environment_slug == ENV_PRODUCTION else f"?{urlencode({'env': service.environment_slug})}"
    return f"/projects/{quote(service.project_slug)}/apps/{quote(opens.stack)}/domains{env}"


def use_of(
    record: CloudflareDNSRecord, addresses: dict[str, Opens], mail: dict[str, str], mail_host: str
) -> Use | None:
    """``mail`` is each mail domain and the page that manages it."""
    name = record.name.rstrip(".").lower()
    if record.type in _LEADS and name in addresses:
        opens = addresses[name]
        label = f"Opens {opens.service.name} in {opens.service.project_name}" if opens.service else "Opens an app"
        return Use("app", label, _app_path(opens))
    if name.startswith("_tetra-challenge."):
        opens = addresses.get(name.removeprefix("_tetra-challenge."))
        return Use("proof", "Proves that the address is yours", _app_path(opens) if opens else "")
    if record.type in _LEADS and mail_host and name == mail_host:
        return Use("mail", "Leads to the mail server")
    for domain, path in mail.items():
        if record.type == "MX" and name == domain:
            return Use("mail", f"Brings mail to {domain}", path)
        if record.type == "TXT" and name == domain and record.content.strip('"').lower().startswith("v=spf1"):
            return Use("mail", f"Says who may send mail as {domain}", path)
        if not name.endswith(f".{domain}"):
            continue
        front = name.removesuffix(f".{domain}")
        if front.endswith("._domainkey"):
            return Use("mail", f"Signs mail from {domain}", path)
        if front in _FOR_MAIL or (record.type == "SRV" and front.split(".")[0] in _MAIL_SERVICES):
            return Use("mail", f"Mail settings of {domain}", path)
    return None


def project_of(entry: DomainEntry, mail: str) -> str:
    """The first project that has this mail domain through an address of its app, or ""."""
    return next((
        h.service.project_slug for h in entry.hostnames
        if h.service and f".{mail}".endswith(f".{brings(h.hostname)}")
    ), "")


class RecordUses:
    def __init__(self, request: Request, session: AsyncSession, tenant_id: str | None) -> None:
        self.request = request
        self.session = session
        self.team = tenant_id or ""

    async def mail_projects(self) -> dict[str, str]:
        """The mail domains that were put into a project by hand, and its address."""
        rows = await self.session.execute(
            select(TenantResource.external_id, WorkspaceProject.slug)
            .join(WorkspaceProject, WorkspaceProject.id == TenantResource.project_id)
            .where(
                TenantResource.tenant_id == self.team,
                TenantResource.provider == PROVIDER_MAILCOW,
                TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN,
            )
        )
        return {name: slug for name, slug in rows}

    async def of(self, records: Iterable[CloudflareDNSRecord]) -> dict[str, Use]:
        """By the record's id. Those the panel knows nothing about are left out."""
        entries = (await DomainsOverviewService(self.request, self.session).load(self.team or None)).domains
        by_hand = await self.mail_projects()
        mail: dict[str, str] = {}
        addresses: dict[str, Opens] = {}
        for entry in entries:
            for domain in entry.mail:
                name = domain.domain_name
                slug = by_hand.get(name) or project_of(entry, name)
                page = f"/projects/{quote(slug)}/mail" if slug else f"/domains/{quote(entry.name)}/mail"
                mail[name] = f"{page}?{urlencode({'mail': name})}"
            for host in entry.hostnames:
                addresses[host.hostname] = Opens(host.hostname, host.stack, host.service)
        addresses = {**await self._automatic(), **addresses}
        # The longest first: news.shop.example before shop.example.
        mail = dict(sorted(mail.items(), key=lambda item: -len(item[0])))
        host = get_settings().mail_hostname.lower()
        found = ((record.id, use_of(record, addresses, mail, host)) for record in records)
        return {record_id: use for record_id, use in found if use}

    async def _automatic(self) -> dict[str, Opens]:
        """The addresses that apps got from the panel."""
        if not self.team:
            return {}
        rows = await WorkspaceService(self.session).list_apps(tenant_id=self.team)
        return {
            row.app.domain.lower(): Opens(
                row.app.domain, row.app.external_id,
                ServiceRef(row.app.name, row.app.kind, row.project.slug, row.project.name, row.environment.slug),
            )
            for row in rows
            if row.app.domain
        }
