"""`/api/v1/mail`: what is backed up of a mailbox, and bringing it back.

Mail is backed up by the core, so this works with the Backups plugin off."""

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, require_team_manager
from app.config import get_settings
from app.db import DB_SESSION, session_scope
from app.models import AdminUser, Tenant
from app.models.backup import Backup, BackupMailbox, MailboxRestore
from app.modules.backups.mailboxes import Mailboxes
from app.modules.backups.owners import owners
from app.modules.backups.restore import BackupNotFound
from app.modules.backups.service import mail_is_late, standing
from app.modules.backups.stores import BackupsNotReady
from app.modules.mail.service import MailService, generate_password
from app.services.audit import record
from app.services.http import ProviderAPIError
from app.services.quota import format_gb
from app.services.tenant_resources import TenantResourceFilter
from app.times import aware, utc_now

logger = logging.getLogger("tetra.backups")

MB = 1024**2
SILENT = "Mail can't be reached right now."
# What the panel gives a mailbox when nobody says how large it should be.
_USUAL_MB = 3072

router = APIRouter(prefix="/api/v1/mail", tags=["api"])


class DeletedMailbox(BaseModel):
    address: str
    last_at: datetime


class MailBackupsOut(BaseModel):
    # False until a platform admin has set backups up.
    ready: bool
    has_storage: bool
    last_at: datetime | None
    # Whether the last one is off the server too.
    last_away: bool
    # There should be a newer one.
    late: bool
    # Mailboxes that aren't there any more, and can be brought back.
    deleted: list[DeletedMailbox]


class MailboxBackupOut(BaseModel):
    id: str
    created_at: datetime
    messages: int
    bytes: int
    here: bool
    away: bool

    @classmethod
    def of(cls, backup: Backup, held: BackupMailbox) -> "MailboxBackupOut":
        return cls(
            id=backup.id, created_at=aware(backup.created_at), messages=held.messages,
            bytes=held.bytes, here=bool(backup.here_id), away=bool(backup.away_id),
        )


class MailboxRestoreOut(BaseModel):
    id: str
    # Empty until mail goes into it.
    folder: str
    status: str  # waiting | running | ok | error
    error: str
    messages: int | None
    backup_at: datetime | None
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def of(cls, wanted: MailboxRestore, backup: Backup | None) -> "MailboxRestoreOut":
        return cls(
            id=wanted.id, folder=wanted.folder, status=wanted.status, error=wanted.error,
            messages=wanted.messages, backup_at=aware(backup.created_at) if backup else None,
            created_at=aware(wanted.created_at),
            finished_at=aware(wanted.finished_at) if wanted.finished_at else None,
        )


class MailboxBackupsOut(BaseModel):
    ready: bool
    has_storage: bool
    last_at: datetime | None
    last_away: bool
    backups: list[MailboxBackupOut]
    restores: list[MailboxRestoreOut]


class MailboxRestoreIn(BaseModel):
    backup_id: str


class MailboxRestoreStarted(BaseModel):
    """`password` is set only when the mailbox had to be made again: shown this once."""

    restore: MailboxRestoreOut
    password: str = ""
    # When it is smaller than it was, as the plan has no more left.
    note: str = ""


def _refusal(exc: Exception) -> HTTPException:
    if isinstance(exc, BackupNotFound):
        return HTTPException(404, "There is no such backup.")
    if isinstance(exc, BackupsNotReady):
        return HTTPException(409, str(exc))
    if isinstance(exc, ProviderAPIError) and exc.status_code in (403, 404, 409, 422):
        return HTTPException(exc.status_code, str(exc))
    return HTTPException(503, SILENT)


_REFUSALS = (BackupNotFound, BackupsNotReady, ProviderAPIError)


async def _everybody(session: AsyncSession, admin: AdminUser) -> bool:
    return await TenantResourceFilter(session, admin.tenant_id).is_platform()


@router.get("/domains/{domain}/backups", response_model=MailBackupsOut)
async def domain_backups(
    domain: str, request: Request, session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> MailBackupsOut:
    domain = domain.strip().lower()
    try:
        there = await MailService(request).addresses_in(session, admin.tenant_id, domain)
    except _REFUSALS as exc:
        raise _refusal(exc) from exc
    held = await Mailboxes().in_domain(
        session, admin.tenant_id or "", domain, everybody=await _everybody(session, admin)
    )
    ready, has_storage = await standing(session)
    newest = max((backup for backup, _ in held), key=lambda b: aware(b.created_at), default=None)
    last_at = aware(newest.created_at) if newest else None
    return MailBackupsOut(
        ready=ready, has_storage=has_storage, last_at=last_at,
        last_away=bool(newest and newest.away_id), late=last_at is not None and await mail_is_late(session, utc_now()),
        deleted=[
            DeletedMailbox(address=box.address, last_at=aware(backup.created_at))
            for backup, box in held if box.address.lower() not in there
        ],
    )


@router.get("/mailboxes/{address}/backups", response_model=MailboxBackupsOut)
async def mailbox_backups(
    address: str, request: Request, session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> MailboxBackupsOut:
    address = address.strip().lower()
    try:
        await MailService(request).check_mailbox(session, admin.tenant_id, address)
    except _REFUSALS as exc:
        raise _refusal(exc) from exc
    boxes, team = Mailboxes(), admin.tenant_id or ""
    everybody = await _everybody(session, admin)
    held = await boxes.holding(session, team, address, everybody=everybody)
    wanted = await boxes.restores(session, team, address, everybody=everybody)
    ready, has_storage = await standing(session)
    return MailboxBackupsOut(
        ready=ready, has_storage=has_storage,
        last_at=aware(held[0][0].created_at) if held else None,
        last_away=bool(held and held[0][0].away_id),
        backups=[MailboxBackupOut.of(backup, box) for backup, box in held],
        restores=[MailboxRestoreOut.of(w, await session.get(Backup, w.backup_id)) for w in wanted],
    )


@router.post(
    "/mailboxes/{address}/restore", response_model=MailboxRestoreStarted, status_code=202,
)
async def restore_mailbox(
    address: str, body: MailboxRestoreIn, request: Request, session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(require_team_manager),
) -> MailboxRestoreStarted:
    if not get_settings().enable_provider_actions:
        raise HTTPException(403, "Provider actions are disabled (ENABLE_PROVIDER_ACTIONS=false).")
    address = address.strip().lower()
    service, boxes, team = MailService(request), Mailboxes(), admin.tenant_id or ""
    password, note = "", ""
    try:
        await service.check_mailbox(session, admin.tenant_id, address)
        everybody = await _everybody(session, admin)
        now = await service.mailbox_now(address)
        if now is not None and now.off:
            raise BackupsNotReady("This mailbox is switched off. Switch it on first.")
        # The queue writes in a session of its own, and SQLite has one writer.
        await session.commit()
        room = max(now.quota_bytes - now.quota_used_bytes, 0) if now and now.quota_bytes else None
        wanted = await boxes.accept(team, body.backup_id, address, room, everybody=everybody)
        try:
            await boxes.look_first(body.backup_id, address)
            if now is None:
                password = generate_password()
                owner = (await owners(session)).of_domain(address) if everybody else ""
                note = await _make_again(
                    service, session, team, owner or team, address, body.backup_id, password
                )
        except BaseException:  # The plan's refusal too, which is answered elsewhere.
            await session.rollback()
            await boxes.withdraw(wanted.id)
            raise
    except _REFUSALS as exc:
        raise _refusal(exc) from exc
    boxes.begin(wanted.id)
    backup = await session.get(Backup, body.backup_id)
    try:
        async with session_scope() as own:
            at = f"of {aware(backup.created_at):%Y-%m-%d %H:%M} UTC" if backup else ""
            account = (await owners(own)).of(address) or None if everybody else None
            record(own, admin, "mail.restore", address, f"{at}, made again" if password else at, account=account)
    except Exception:  # noqa: BLE001 — it has begun, and the password is shown only in this answer
        logger.exception("bringing back mail of %s isn't in the activity", address)
    return MailboxRestoreStarted(restore=MailboxRestoreOut.of(wanted, backup), password=password, note=note)


def _amount(mb: int) -> str:
    return format_gb(mb) if mb >= 1024 else f"{mb} MB"


async def _make_again(
    service: MailService, session: AsyncSession, asking: str, team: str, address: str, backup_id: str,
    password: str,
) -> str:
    """A mailbox that was deleted, for the team that has its domain. It gets the size that it had,
    more when its mail needs that, and less when the plan has less left, which the answer says."""
    if await service.is_alias(address):
        raise BackupsNotReady(
            "This address is an alias now. Delete the alias first, then bring the mailbox back."
        )
    held = await session.get(BackupMailbox, (backup_id, address))
    assert held is not None  # It was accepted.
    needs = -(-held.bytes * 11 // (10 * MB))
    size = max(-(-held.quota_bytes // MB) or _USUAL_MB, needs)
    usage = await service.usage_for_tenant(session, team)
    theirs = await session.get(Tenant, team) if team != asking else None
    plan, more = "your plan", "ask for a larger plan"
    if theirs is not None:
        plan, more = f"the plan of {theirs.name}", "give them a larger one"
        if not usage.unlimited and usage.mailboxes_used >= usage.mailboxes_limit:
            raise BackupsNotReady(f"There is no mailbox left in {plan}. Delete one, or {more}.")
    # Without room for one more mailbox the plan's own refusal says so, below.
    wished = size
    if not usage.unlimited and usage.mailboxes_used < usage.mailboxes_limit:
        left = max(usage.storage_mb_limit - usage.storage_mb_used, 0)
        if left < needs:
            raise BackupsNotReady(
                f"This mailbox needs {_amount(needs)}, and {plan} has {_amount(left)} of mail left. "
                f"Make room, or {more}."
            )
        size = min(size, left) or 1
    local_part, _, domain = address.partition("@")
    try:
        await service.create_mailbox_for_tenant(
            session, team, local_part=local_part, domain=domain, password=password, quota_mb=size,
        )
    except ProviderAPIError as exc:
        if exc.status_code != 422:
            raise
        logger.warning("%s couldn't be made again: %s", address, exc)
        raise BackupsNotReady(
            "The mail server didn't make this mailbox again. Ask the platform's admin."
        ) from exc
    await session.commit()
    if not held.quota_bytes:
        return f"It had no limit. Its size is {_amount(size)} now."
    if _amount(size) == _amount(wished):
        return ""
    return f"Its size is {_amount(size)} now instead of {_amount(wished)}, as {plan} has no more left."
