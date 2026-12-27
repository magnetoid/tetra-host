"""`/api/v1`: what the console's Mail tab needs besides the endpoints in ``api/routes.py``."""

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.contracts import MailAliasSummary, MailboxSummary
from app.api.deps import get_current_api_admin, require_team_manager
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.backups.mailboxes import Mailboxes
from app.modules.mail.service import MailService
from app.services.audit import record
from app.services.http import ProviderAPIError
from app.services.tenant_resources import TenantResourceFilter

SILENT = "Mail can't be reached right now."

router = APIRouter(prefix="/api/v1", tags=["api"])


class MailSetup(BaseModel):
    """Whether mail can be set up on a domain, and if not, why. Never who has it."""

    allowed: bool
    reason: str = ""


class MailUsageOut(BaseModel):
    """A team's mail against its plan. Storage counts what is given to each mailbox."""

    mailboxes_used: int
    mailboxes_limit: int
    storage_mb_used: int
    storage_mb_limit: int
    unlimited: bool = False


class MailRecordCheck(BaseModel):
    """One record the domain needs: what is wanted, what DNS has, and how they compare.
    ``unknown`` is true when DNS couldn't be read."""

    type: str
    name: str
    wanted: str
    found: list[str] = []
    state: str  # ok | missing | different
    unknown: bool = False


class MailClientSettings(BaseModel):
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_ports: list[int]


class MailDomainDetail(BaseModel):
    domain: str
    active: bool
    mailboxes: list[MailboxSummary]
    aliases: list[MailAliasSummary]
    records: list[MailRecordCheck]
    usage: MailUsageOut
    webmail_url: str = ""
    client_settings: MailClientSettings | None = None
    # Null when none of its mailboxes was ever backed up.
    last_backup_at: datetime | None = None


class MailRecordsAdded(BaseModel):
    dns_zone: str
    dns_records: list[dict[str, str]]


def _refusal(exc: ProviderAPIError) -> HTTPException:
    """What the person is told: the service's own sentence for a refusal, and one plain
    sentence when Mailcow or Cloudflare can't be reached."""
    if exc.status_code in (403, 404, 409):
        return HTTPException(status_code=exc.status_code, detail=str(exc))
    return HTTPException(status_code=503, detail=SILENT)


@router.get("/mail/domains/{domain}", response_model=MailDomainDetail)
async def api_mail_domain(
    domain: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> MailDomainDetail:
    try:
        detail = await MailService(request).domain_detail(session, admin.tenant_id, domain)
    except ProviderAPIError as exc:
        raise _refusal(exc) from exc
    last_backup_at = await Mailboxes().last_in_domain(
        session, admin.tenant_id or "", detail["domain"],
        everybody=await TenantResourceFilter(session, admin.tenant_id).is_platform(),
    )
    return MailDomainDetail(
        **{
            **detail,
            "last_backup_at": last_backup_at,
            "mailboxes": [
                MailboxSummary(**m.model_dump(), percent_used=m.percent_used)
                for m in detail["mailboxes"]
            ],
            "aliases": [MailAliasSummary(**a.model_dump()) for a in detail["aliases"]],
            "usage": MailUsageOut(**asdict(detail["usage"])),
        },
    )


@router.post(
    "/mail/domains/{domain}/records", response_model=MailRecordsAdded,
    dependencies=[Depends(require_team_manager)],
)
async def api_mail_add_records(
    domain: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> MailRecordsAdded:
    try:
        zone, report = await MailService(request).add_missing_records(session, admin.tenant_id, domain)
    except ProviderAPIError as exc:
        raise _refusal(exc) from exc
    added = sum(1 for r in report if r["status"] == "created")
    record(session, admin, "mail.records", domain.strip().lower(), f"{added} added")
    return MailRecordsAdded(dns_zone=zone, dns_records=report)


@router.get("/mail/usage", response_model=MailUsageOut)
async def api_mail_usage(
    request: Request,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> MailUsageOut:
    try:
        usage = await MailService(request).usage_for_tenant(session, admin.tenant_id)
    except ProviderAPIError as exc:
        raise HTTPException(status_code=503, detail=SILENT) from exc
    return MailUsageOut(**asdict(usage))


@router.get("/mail/domains/{domain}/setup", response_model=MailSetup)
async def api_mail_setup(
    domain: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> MailSetup:
    try:
        reason = await MailService(request).setup_refusal(session, admin.tenant_id, domain)
    except ProviderAPIError as exc:
        raise HTTPException(status_code=503, detail=SILENT) from exc
    return MailSetup(allowed=not reason, reason=reason)
