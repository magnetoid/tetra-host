"""`/api/v1/mail`: a team's mail domains and all that is in them. What a project shows of them is in
``project_api.py``."""

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import ActionResponse, ProviderSummary, paginate, project_of, provider_summary
from app.api.deps import (
    get_current_api_admin,
    require_mail_keeper,
    require_platform_admin,
    require_team_manager,
)
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.backups.mailboxes import Mailboxes
from app.modules.backups.owners import owners
from app.modules.mail.schemas import (
    MailAliasCreateRequest,
    MailAliasSummary,
    MailAppPasswordCreateRequest,
    MailAppPasswordCreateResponse,
    MailAppPasswordSummary,
    MailboxChanged,
    MailboxCreateRequest,
    MailboxEditRequest,
    MailboxSummary,
    MailDkimResponse,
    MailDnsRecordReport,
    MailDomainCreateRequest,
    MailDomainCreateResponse,
    MailDomainSummary,
    MailQuarantineActionRequest,
    MailQuarantineDeleteRequest,
    MailQuarantineItem,
    MailRelayhostCreateRequest,
    MailRelayhostCreateResponse,
    MailRelayhostSummary,
    MailResponse,
)
from app.modules.mail.service import MailService, generate_password
from app.services.audit import record
from app.services.http import ProviderAPIError
from app.services.reach import is_limited
from app.services.tenant_resources import TenantResourceFilter

SILENT = "Mail can't be reached right now."

router = APIRouter(prefix="/api/v1", tags=["api"])

# Changing mail is for a team's owners and admins; members look.
# A mail domain, and the DNS that goes with it.
_SET_UP = [Depends(require_team_manager)]
_WRITE = [Depends(require_mail_keeper)]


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
    # Null for somebody who was given only some projects: it is of the whole account.
    usage: MailUsageOut | None = None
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
            "usage": None if is_limited(admin) else MailUsageOut(**asdict(detail["usage"])),
        },
    )


async def _account(session: AsyncSession, admin: AdminUser, *names: str) -> str | None:
    """Whose mail it is, when platform staff change another account's. None when it is their own, nobody's or
    of several accounts."""
    if not await TenantResourceFilter(session, admin.tenant_id).is_platform():
        return None
    has = await owners(session)
    accounts = {has.of(name) for name in names}
    return accounts.pop() or None if len(accounts) == 1 else None


@router.post(
    "/mail/domains/{domain}/records", response_model=MailRecordsAdded,
    dependencies=_SET_UP,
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
    account = await _account(session, admin, domain)
    record(session, admin, "mail.records", domain.strip().lower(), f"{added} added", account=account)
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


def _mailbox_change(payload: MailboxEditRequest) -> str:
    """What changed on a mailbox, for the record: never the password itself."""
    parts = []
    if payload.quota_mb is not None:
        parts.append(f"quota {payload.quota_mb}")
    if payload.name is not None:
        parts.append("name")
    if payload.active is not None:
        parts.append("active" if payload.active else "inactive")
    if payload.password is not None:
        parts.append("password")
    return ", ".join(parts)


@router.get("/mail", response_model=MailResponse)
async def api_mail(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailResponse:
    service = MailService(request)
    providers: list[ProviderSummary] = []
    domains = []
    mailboxes = []
    try:
        domains, mailboxes = await service.load_for_tenant(
            session,
            current_admin.tenant_id,
            refresh=request.query_params.get("refresh") == "1",
        )
        detail = "Credentials missing"
        if service.client.is_configured():
            detail = f"{len(domains)} domains · {len(mailboxes)} mailboxes"
        providers.append(provider_summary("Mailcow", service.client.is_configured(), detail))
    except ProviderAPIError as exc:
        providers.append(ProviderSummary(name="Mailcow", status="degraded", detail=str(exc)))

    return MailResponse(
        providers=providers,
        domains=[MailDomainSummary(**domain.model_dump()) for domain in domains],
        mailboxes=[
            MailboxSummary(**mailbox.model_dump(), percent_used=mailbox.percent_used)
            for mailbox in mailboxes
        ],
    )


@router.post("/mail/domains", response_model=MailDomainCreateResponse, dependencies=_SET_UP)
async def api_create_mail_domain(
    payload: MailDomainCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailDomainCreateResponse:
    project_id = await project_of(session, current_admin, payload.project)
    service = MailService(request)
    result = await service.create_domain_for_tenant(
        session, current_admin.tenant_id, payload.domain,
        description=payload.description, quota_mb=payload.quota_mb, project_id=project_id,
    )
    account = await _account(session, current_admin, payload.domain)
    record(session, current_admin, "mail.domain_add", payload.domain, account=account)
    return MailDomainCreateResponse(
        domain=result["domain"],
        dkim_name=result["dkim_name"],
        dkim_txt=result["dkim_txt"],
        relay_assigned=result["relay_assigned"],
        dns_zone=result["dns_zone"],
        dns_records=[MailDnsRecordReport(**record) for record in result["dns_records"]],
    )


@router.delete("/mail/domains/{domain}", response_model=ActionResponse, dependencies=_SET_UP)
async def api_delete_mail_domain(
    domain: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    account = await _account(session, current_admin, domain)  # Afterwards nobody has it.
    await service.delete_domain_for_tenant(session, current_admin.tenant_id, domain)
    record(session, current_admin, "mail.domain_delete", domain, account=account)
    return ActionResponse(
        message=f"Mail domain {domain} deleted. DNS records were left in place — "
        "remove MX/SPF/DKIM/DMARC manually if the domain is retired."
    )


@router.post("/mail/mailboxes", response_model=MailboxChanged, dependencies=_WRITE)
async def api_create_mailbox(
    payload: MailboxCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailboxChanged:
    service = MailService(request)
    made = "" if payload.password else generate_password()
    username = await service.create_mailbox_for_tenant(
        session, current_admin.tenant_id,
        local_part=payload.local_part, domain=payload.domain,
        password=payload.password or made, name=payload.name, quota_mb=payload.quota_mb,
    )
    account = await _account(session, current_admin, username)
    record(session, current_admin, "mail.mailbox_add", username, account=account)
    return MailboxChanged(message=f"Mailbox {username} created.", username=username, password=made)


@router.patch("/mail/mailboxes/{username}", response_model=MailboxChanged, dependencies=_WRITE)
async def api_edit_mailbox(
    username: str,
    payload: MailboxEditRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailboxChanged:
    service = MailService(request)
    if payload.password and len(payload.password) < 8:
        # Said here, not in the request model, whose refusal would echo the password back.
        raise HTTPException(status_code=422, detail="Use at least 8 characters.")
    made = generate_password() if payload.password == "" else ""
    await service.edit_mailbox_for_tenant(
        session, current_admin.tenant_id, username,
        quota_mb=payload.quota_mb, name=payload.name,
        active=payload.active, password=payload.password or made or None,
    )
    account = await _account(session, current_admin, username)
    record(session, current_admin, "mail.mailbox_update", username, _mailbox_change(payload), account=account)
    return MailboxChanged(message=f"Mailbox {username} updated.", username=username, password=made)


@router.delete("/mail/mailboxes/{username}", response_model=ActionResponse, dependencies=_WRITE)
async def api_delete_mailbox(
    username: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    account = await _account(session, current_admin, username)  # Afterwards nobody has it.
    await service.delete_mailbox_for_tenant(session, current_admin.tenant_id, username)
    record(session, current_admin, "mail.mailbox_delete", username, account=account)
    return ActionResponse(message=f"Mailbox {username} deleted.")


@router.get(
    "/mail/mailboxes/{username}/app-passwords",
    response_model=list[MailAppPasswordSummary],
)
async def api_list_app_passwords(
    username: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[MailAppPasswordSummary]:
    service = MailService(request)
    items = await service.list_app_passwords_for_tenant(
        session, current_admin.tenant_id, username
    )
    return [MailAppPasswordSummary(**item.model_dump()) for item in items]


@router.post(
    "/mail/mailboxes/{username}/app-passwords",
    response_model=MailAppPasswordCreateResponse,
    dependencies=_WRITE,
)
async def api_create_app_password(
    username: str,
    payload: MailAppPasswordCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailAppPasswordCreateResponse:
    service = MailService(request)
    result = await service.create_app_password_for_tenant(
        session, current_admin.tenant_id, username, app_name=payload.app_name
    )
    account = await _account(session, current_admin, username)
    record(session, current_admin, "mail.app_password_add", username, payload.app_name, account=account)
    return MailAppPasswordCreateResponse(**result)


@router.delete(
    "/mail/mailboxes/{username}/app-passwords/{app_passwd_id}",
    response_model=ActionResponse,
    dependencies=_WRITE,
)
async def api_delete_app_password(
    username: str,
    app_passwd_id: int,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    await service.delete_app_password_for_tenant(
        session, current_admin.tenant_id, username, app_passwd_id
    )
    account = await _account(session, current_admin, username)
    record(session, current_admin, "mail.app_password_delete", username, account=account)
    return ActionResponse(message="App password deleted.")


@router.get("/mail/quarantine", response_model=list[MailQuarantineItem])
async def api_list_quarantine(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    domain: str | None = Query(None, description="Only messages held for this domain."),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[MailQuarantineItem]:
    service = MailService(request)
    items = await service.list_quarantine_for_tenant(session, current_admin.tenant_id)
    if domain:
        suffix = f"@{domain.strip().lower()}"
        items = [item for item in items if item.rcpt.lower().endswith(suffix)]
    payload = [MailQuarantineItem(**item.model_dump()) for item in items]
    return paginate(response, payload, limit, offset)


@router.post("/mail/quarantine/actions", response_model=ActionResponse, dependencies=_WRITE)
async def api_quarantine_action(
    payload: MailQuarantineActionRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    domains = await service.act_on_quarantine_for_tenant(
        session, current_admin.tenant_id, ids=payload.ids, action=payload.action
    )
    action = "mail.held_release" if payload.action == "release" else f"mail.held_{payload.action}"
    account = await _account(session, current_admin, *domains)
    record(session, current_admin, action, ", ".join(domains), f"{len(payload.ids)} held", account=account)
    return ActionResponse(message=f"Quarantine: {payload.action} applied to {len(payload.ids)} item(s).")


@router.post("/mail/quarantine/delete", response_model=ActionResponse, dependencies=_WRITE)
async def api_quarantine_delete(
    payload: MailQuarantineDeleteRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    domains = await service.delete_quarantine_for_tenant(
        session, current_admin.tenant_id, ids=payload.ids
    )
    account = await _account(session, current_admin, *domains)
    record(session, current_admin, "mail.held_delete", ", ".join(domains), f"{len(payload.ids)} held", account=account)
    return ActionResponse(message=f"Quarantine: deleted {len(payload.ids)} item(s).")


@router.get("/mail/aliases", response_model=list[MailAliasSummary])
async def api_mail_aliases(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[MailAliasSummary]:
    service = MailService(request)
    aliases = await service.aliases_for_tenant(
        session, current_admin.tenant_id,
        refresh=request.query_params.get("refresh") == "1",
    )
    items = [MailAliasSummary(**alias.model_dump()) for alias in aliases]
    return paginate(response, items, limit, offset)


@router.post("/mail/aliases", response_model=ActionResponse, dependencies=_WRITE)
async def api_create_mail_alias(
    payload: MailAliasCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    await service.create_alias_for_tenant(
        session, current_admin.tenant_id, address=payload.address, goto=payload.goto
    )
    account = await _account(session, current_admin, payload.address)
    record(session, current_admin, "mail.alias_add", payload.address, account=account)
    return ActionResponse(message=f"Alias {payload.address} → {payload.goto} created.")


@router.delete("/mail/aliases/{alias_id}", response_model=ActionResponse, dependencies=_WRITE)
async def api_delete_mail_alias(
    alias_id: int,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    address = await service.delete_alias_for_tenant(session, current_admin.tenant_id, alias_id)
    account = await _account(session, current_admin, address)
    record(session, current_admin, "mail.alias_delete", address, account=account)
    return ActionResponse(message=f"Alias {alias_id} deleted.")


@router.get("/mail/domains/{domain}/dkim", response_model=MailDkimResponse)
async def api_mail_dkim(
    domain: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailDkimResponse:
    service = MailService(request)
    dkim = await service.dkim_for_tenant(session, current_admin.tenant_id, domain)
    return MailDkimResponse(**dkim)


@router.get("/mail/relayhosts", response_model=list[MailRelayhostSummary])
async def api_list_mail_relayhosts(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: AdminUser = Depends(require_platform_admin),
) -> list[MailRelayhostSummary]:
    service = MailService(request)
    hosts = await service.list_relayhosts()
    items = [MailRelayhostSummary(**host) for host in hosts]
    return paginate(response, items, limit, offset)


@router.post("/mail/relayhosts", response_model=MailRelayhostCreateResponse)
async def api_create_mail_relayhost(
    payload: MailRelayhostCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> MailRelayhostCreateResponse:
    """ESP relay credentials are a platform secret — platform admins only."""
    service = MailService(request)
    relayhost_id = await service.create_relayhost(
        hostname=payload.hostname, username=payload.username, password=payload.password
    )
    record(session, current_admin, "mail.relay_add", payload.hostname)
    return MailRelayhostCreateResponse(relayhost_id=relayhost_id)
