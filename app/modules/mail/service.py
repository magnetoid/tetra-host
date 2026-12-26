"""Mail service — tenant-scoped Mailcow reads AND writes (Phase 2, ADR 0015).

Writes are gated by ENABLE_PROVIDER_ACTIONS and tenant ownership (TenantResource
rows, fail-closed). Creating a domain runs the full platform flow: mailcow domain →
DKIM generation → optional ESP relayhost assignment → best-effort DNS automation
(MX/SPF/DKIM/DMARC through the tenant's Cloudflare zone), returning a per-record
report instead of failing the whole operation on a DNS hiccup.
"""

import asyncio
import logging
import secrets
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Request
from sqlalchemy import and_, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Domain, TenantResource
from app.models.domain import DOMAIN_VERIFIED
from app.models.tenant_resource import (
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_MAIL_DOMAIN,
    RESOURCE_TYPE_MAILBOX,
)
from app.modules.dns.service import DnsService
from app.modules.domains import dns_lookup
from app.modules.mail.records import compare
from app.services.cloudflare import CloudflareDNSRecord, CloudflareZone
from app.services.http import ProviderAPIError
from app.services.mailcow import (
    MailcowAlias,
    MailcowAppPassword,
    MailcowClient,
    MailcowDomain,
    MailcowMailbox,
    MailcowQuarantineItem,
    is_address,
)
from app.services.quota import MailUsage, QuotaExceeded, QuotaService
from app.services.tenant_resources import TenantResourceFilter

logger = logging.getLogger(__name__)

# App-password plaintext is write-only in mailcow (stored hashed, never echoed),
# so we generate a strong secret here and reveal it to the caller exactly once.
_APP_PW_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"  # no ambiguous 0/o/1/l


def generate_password() -> str:
    """A password the panel makes for a mailbox or an app: 5 groups of 4 unambiguous
    characters (e.g. xf29-kd81-…), about 100 bits, easy to read out."""
    groups = ["".join(secrets.choice(_APP_PW_ALPHABET) for _ in range(4)) for _ in range(5)]
    return "-".join(groups)


NOT_YOURS = "Add this domain under Domains first."
TAKEN = "This domain already has mail set up."
UNREADABLE = (
    "The DNS records of this domain couldn't be read, so nothing was added. "
    "Try again in a few minutes."
)
DIFFERENT = "A different record is there. Change it where you keep this domain's DNS."
MAIL_ELSEWHERE = "This domain's mail goes to another server, so this wasn't added."
NOT_KEPT_HERE = "This domain's DNS isn't kept here. Add these records where it is."
NO_MAIL = "Your plan doesn't include mail. Ask for a larger plan."


def _has_mailboxes(domain: str, what: str) -> ProviderAPIError:
    them = "it" if what == "1 mailbox" else "them"
    return ProviderAPIError(
        service="Mailcow", status_code=409,
        message=f"{domain} still has {what}. Delete {them} first, then stop its mail.",
    )


def _at(in_zone: list[CloudflareDNSRecord], rtype: str, name: str) -> list[str]:
    """What the zone has at this name, of this type."""
    return [
        r.content for r in in_zone if r.type == rtype and r.name.rstrip(".").lower() == name.lower()
    ]


def _to_leave(checks: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    """The records not to add, by (type, name), and why. A second SPF or DMARC would break
    both. While mail goes to another server, our SPF and DMARC would have the mail that is
    sent from there taken for spam; DKIM only adds a key."""
    elsewhere = any(c["type"] == "MX" and c["state"] == "different" for c in checks)
    leave = {}
    for c in checks:
        if c["state"] != "missing":
            leave[c["type"], c["name"]] = "Already there." if c["state"] == "ok" else DIFFERENT
        elif elsewhere and not c["wanted"].lower().startswith("v=dkim1"):
            leave[c["type"], c["name"]] = MAIL_ELSEWHERE
    return leave


# One mail write at a time per team, so two at once can't both pass the plan's check.
# The panel runs one process (systemd/tetra-host.service), so a lock in it is enough.
# A lock belongs to its event loop, so the key has the loop too (tests start a loop each).
_team_locks: defaultdict[tuple[int, str], asyncio.Lock] = defaultdict(asyncio.Lock)


@asynccontextmanager
async def _one_at_a_time(tenant_id: str | None):
    async with _team_locks[(id(asyncio.get_running_loop()), tenant_id or "")]:
        yield

class MailService:
    def __init__(self, request: Request) -> None:
        self.request = request
        self.client = MailcowClient.from_settings(
            http_client=request.app.state.http_client,
            cache=request.app.state.cache,
        )
        settings = get_settings()
        self.actions_enabled = settings.enable_provider_actions
        self.mail_hostname = settings.mail_hostname
        self.spf_record = settings.mail_spf_record
        self.dmarc_record = settings.mail_dmarc_record
        self.default_relayhost_id = settings.mail_default_relayhost_id

    # ── Reads ───────────────────────────────────────────────────────────────

    async def load(self, refresh: bool = False) -> tuple[list[MailcowDomain], list[MailcowMailbox]]:
        domains = await self.client.list_domains(refresh=refresh)
        mailboxes = await self.client.list_mailboxes(refresh=refresh)
        return domains, mailboxes

    async def load_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        *,
        refresh: bool = False,
    ) -> tuple[list[MailcowDomain], list[MailcowMailbox]]:
        domains, mailboxes = await self.load(refresh=refresh)
        return await TenantResourceFilter(session, tenant_id).filter_mail(domains, mailboxes)

    async def aliases_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, *, refresh: bool = False
    ) -> list[MailcowAlias]:
        aliases = await self.client.list_aliases(refresh=refresh)
        return await TenantResourceFilter(session, tenant_id).filter_aliases(aliases)

    async def dkim_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> dict[str, str]:
        await self._ensure_domain_access(session, tenant_id, domain)
        dkim = await self.client.get_dkim(domain)
        selector = str(dkim.get("dkim_selector") or "dkim")
        txt = str(dkim.get("dkim_txt") or "")
        return {
            "domain": domain,
            "dkim_name": f"{selector}._domainkey.{domain}" if txt else "",
            "dkim_txt": txt,
        }

    # ── Guards ──────────────────────────────────────────────────────────────

    def _require_actions(self) -> None:
        if not self.actions_enabled:
            raise ProviderAPIError(
                service="Mailcow",
                message="Provider actions are disabled (ENABLE_PROVIDER_ACTIONS=false).",
                status_code=403,
            )

    async def _domain_accessible(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> bool:
        return await TenantResourceFilter(session, tenant_id).is_resource_accessible(
            provider=PROVIDER_MAILCOW,
            resource_type=RESOURCE_TYPE_MAIL_DOMAIN,
            external_id=domain,
        )

    async def _ensure_domain_access(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> None:
        if not await self._domain_accessible(session, tenant_id, domain):
            # 404, not 403 — do not leak which mail domains exist on the platform.
            raise ProviderAPIError(
                service="Mailcow", message="Mail domain not found.", status_code=404
            )

    async def _mailbox_accessible(
        self, session: AsyncSession, tenant_id: str | None, username: str
    ) -> bool:
        """A mailbox is accessible if it's directly owned OR its domain is owned
        (domain owners implicitly own every mailbox under the domain)."""
        allowed = await TenantResourceFilter(session, tenant_id).is_resource_accessible(
            provider=PROVIDER_MAILCOW,
            resource_type=RESOURCE_TYPE_MAILBOX,
            external_id=username,
        )
        if not allowed and "@" in username:
            allowed = await self._domain_accessible(
                session, tenant_id, username.split("@", 1)[-1]
            )
        return allowed

    async def _ensure_mailbox_access(
        self, session: AsyncSession, tenant_id: str | None, username: str
    ) -> None:
        if not is_address(username) or not await self._mailbox_accessible(
            session, tenant_id, username
        ):
            # 404, not 403 — don't leak which mailboxes exist on the platform.
            raise ProviderAPIError(
                service="Mailcow", message="Mailbox not found.", status_code=404
            )

    async def check_mailbox(
        self, session: AsyncSession, tenant_id: str | None, address: str
    ) -> None:
        """That it is the team's, whether it is there or was deleted."""
        await self._ensure_mailbox_access(session, tenant_id, address)

    async def mailbox_now(self, address: str) -> MailcowMailbox | None:
        """As Mailcow has it at this moment. Whoever asks has checked whose it is."""
        there = await self.client.list_mailboxes(refresh=True)
        return next((m for m in there if m.username.lower() == address.lower()), None)

    async def is_alias(self, address: str) -> bool:
        """Whether mail to this address goes to others now."""
        there = await self.client.list_aliases(refresh=True)
        return any(alias.address.lower() == address.lower() for alias in there)

    async def addresses_in(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> set[str]:
        """The mailboxes that a domain of the team has now, in small letters."""
        await self._ensure_domain_access(session, tenant_id, domain)
        there = await self.client.list_mailboxes(refresh=True)
        return {m.username.lower() for m in there if m.domain.lower() == domain}

    # ── Domain lifecycle ────────────────────────────────────────────────────

    async def create_domain_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        domain: str,
        *,
        description: str = "",
        quota_mb: int = 10240,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        self._require_actions()
        domain = domain.strip().lower()
        if refusal := await self.setup_refusal(session, tenant_id, domain):
            raise ProviderAPIError(
                service="Mailcow", message=refusal, status_code=403 if refusal == NOT_YOURS else 409
            )
        # The team's plan is the real limit, checked by the panel across all its domains.
        # Mailcow's own caps on the domain only back it up, so they leave the plan room.
        usage = await self.usage_for_tenant(session, tenant_id)
        max_mailboxes = 10
        if not usage.unlimited:
            if usage.mailboxes_limit <= 0 or usage.storage_mb_limit <= 0:
                raise QuotaExceeded(reason=NO_MAIL, limit=0, used=0)
            quota_mb, max_mailboxes = usage.storage_mb_limit, usage.mailboxes_limit
        logger.info("provisioning mail domain %s (tenant %s)", domain, tenant_id)
        try:
            await self.client.create_domain(
                domain,
                description=description,
                quota_mb=quota_mb,
                max_quota_mb=quota_mb,
                # The per-mailbox default must never exceed the domain cap.
                def_quota_mb=min(3072, max(1, quota_mb)),
                max_mailboxes=max_mailboxes,
            )
        except ProviderAPIError as exc:
            # It wasn't there a moment ago, so if it is now, it was made and the answer was lost.
            if not exc.unsure or not await self._made_for_nobody(session, domain):
                raise

        # Register ownership immediately so scoping applies from the first read.
        if tenant_id:
            session.add(
                TenantResource(
                    tenant_id=tenant_id, provider=PROVIDER_MAILCOW,
                    resource_type=RESOURCE_TYPE_MAIL_DOMAIN, external_id=domain,
                    display_name=domain, project_id=project_id,
                )
            )
            # Saved now: the rest takes seconds, in which nobody else could write.
            try:
                await session.commit()
            except Exception:
                # Nobody's in the panel, the domain would be stuck there. It is new and empty.
                try:
                    await self.client.delete_domain(domain)
                except ProviderAPIError:
                    logger.error("mail domain %s is in mailcow but belongs to no team", domain)
                raise

        # Everything past the provider create is best-effort BY CONTRACT: the domain
        # exists and ownership is registered — no enrichment failure (of ANY kind,
        # not just ProviderAPIError) may fail the request.
        # DKIM: generate (may already exist — fine), then read the published key.
        dkim_name = dkim_txt = ""
        try:
            await self.client.generate_dkim(domain)
        except Exception:  # noqa: BLE001
            pass
        try:
            dkim = await self.client.get_dkim(domain)
            dkim_txt = str(dkim.get("dkim_txt") or "")
            if dkim_txt:
                selector = str(dkim.get("dkim_selector") or "dkim")
                dkim_name = f"{selector}._domainkey.{domain}"
        except Exception:  # noqa: BLE001
            logger.warning("could not read DKIM key for mail domain %s", domain)

        # ESP relay: platform default sender-dependent transport, best-effort.
        relay_assigned = False
        if self.default_relayhost_id:
            try:
                await self.client.assign_relayhost(domain, self.default_relayhost_id)
                relay_assigned = True
            except Exception:  # noqa: BLE001
                logger.warning("relayhost assignment failed for mail domain %s", domain)

        try:
            dns_zone, dns_records = await self._provision_mail_dns(
                session, tenant_id, domain, dkim_name=dkim_name, dkim_txt=dkim_txt
            )
        except Exception:  # noqa: BLE001
            logger.warning("mail DNS automation unavailable for %s", domain)
            dns_zone, dns_records = "", [
                {
                    "name": domain, "record_type": "*", "status": "skipped",
                    "detail": "DNS automation unavailable.",
                }
            ]
        return {
            "domain": domain,
            "dkim_name": dkim_name,
            "dkim_txt": dkim_txt,
            "relay_assigned": relay_assigned,
            "dns_zone": dns_zone,
            "dns_records": dns_records,
        }

    async def _made_for_nobody(self, session: AsyncSession, domain: str) -> bool:
        """Whether Mailcow has the domain and no team does."""
        if not any(
            d.domain_name.lower() == domain for d in await self.client.list_domains(refresh=True)
        ):
            return False
        return await session.scalar(
            select(TenantResource.id).where(
                TenantResource.provider == PROVIDER_MAILCOW,
                TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN,
                TenantResource.external_id == domain,
            ).limit(1)
        ) is None

    async def delete_domain_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> None:
        self._require_actions()
        await self._ensure_domain_access(session, tenant_id, domain)
        # Mailcow keeps a domain that has mailboxes, and deleting those is for a person to do.
        left = sum(
            m.domain.lower() == domain.lower() for m in await self.client.list_mailboxes(refresh=True)
        )
        if left:
            raise _has_mailboxes(domain, "1 mailbox" if left == 1 else f"{left} mailboxes")
        logger.info("deleting mail domain %s (tenant %s)", domain, tenant_id)
        try:
            await self.client.delete_domain(domain)
        except ProviderAPIError as exc:
            if "domain_not_empty" in exc.message:
                raise _has_mailboxes(domain, "mailboxes") from exc
            raise
        # Unregister the domain and its mailboxes ACROSS ALL TENANTS — the provider
        # object is gone globally (a platform-scope admin can delete another
        # tenant's domain; leaving the owner's rows behind would fake ownership of
        # a nonexistent domain). DNS records are intentionally left in place
        # (removing records on a possibly-shared zone is riskier than leaving
        # stale ones — surfaced in the API response message).
        await session.execute(
            delete(TenantResource).where(
                TenantResource.provider == PROVIDER_MAILCOW,
                or_(
                    and_(
                        TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN,
                        TenantResource.external_id == domain,
                    ),
                    and_(
                        TenantResource.resource_type == RESOURCE_TYPE_MAILBOX,
                        TenantResource.external_id.like(f"%@{domain}"),
                    ),
                ),
            )
        )

    # ── Mailboxes ───────────────────────────────────────────────────────────

    async def _make_room(self, domain: str, usage: MailUsage, *, add_storage_mb: int) -> None:
        """Mailcow's caps on a domain were set when it was made. Bring them up to what the
        plan allows now, so the plan is the only limit, after a change of plan too.
        Best effort: if Mailcow won't, the write itself says why."""
        if usage.unlimited:
            mailboxes = max(10, usage.mailboxes_used + 1)
            quota_mb = max(10240, usage.storage_mb_used + add_storage_mb)
        else:
            mailboxes, quota_mb = usage.mailboxes_limit, usage.storage_mb_limit
        try:
            await self.client.set_domain_caps(domain, max_mailboxes=mailboxes, quota_mb=quota_mb)
        except ProviderAPIError:
            logger.warning("couldn't raise mailcow caps on domain %s", domain)

    async def _has_mailbox(self, username: str, *, refresh: bool = False) -> bool:
        mailboxes = await self.client.list_mailboxes(refresh=refresh)
        return any(m.username.lower() == username.lower() for m in mailboxes)

    async def create_mailbox_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        *,
        local_part: str,
        domain: str,
        password: str,
        name: str = "",
        quota_mb: int = 3072,
    ) -> str:
        self._require_actions()
        await self._ensure_domain_access(session, tenant_id, domain)
        async with _one_at_a_time(tenant_id):
            usage = await self.usage_for_tenant(session, tenant_id)
            QuotaService.check_mail(usage, add_mailboxes=1, add_storage_mb=quota_mb)
            username = f"{local_part}@{domain}"
            was_there = await self._has_mailbox(username)
            await self._make_room(domain, usage, add_storage_mb=quota_mb)
            logger.info("creating mailbox on domain %s (tenant %s)", domain, tenant_id)
            try:
                await self.client.create_mailbox(
                    local_part, domain, password=password, name=name, quota_mb=quota_mb
                )
            except ProviderAPIError as exc:
                # Made now, with this password, if it is there and wasn't before.
                if not exc.unsure or was_there or not await self._has_mailbox(username, refresh=True):
                    raise
        if tenant_id:
            session.add(
                TenantResource(
                    tenant_id=tenant_id, provider=PROVIDER_MAILCOW,
                    resource_type=RESOURCE_TYPE_MAILBOX, external_id=username,
                    display_name=username,
                )
            )
            await session.flush()
        return username

    async def edit_mailbox_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        username: str,
        *,
        quota_mb: int | None = None,
        name: str | None = None,
        active: bool | None = None,
        password: str | None = None,
    ) -> None:
        self._require_actions()
        await self._ensure_mailbox_access(session, tenant_id, username)
        async with _one_at_a_time(tenant_id):
            if quota_mb is not None:
                usage = await self.usage_for_tenant(session, tenant_id)
                current = next(
                    (m for m in await self.client.list_mailboxes() if m.username == username), None
                )
                now_mb = current.quota_bytes // (1024 * 1024) if current else 0
                QuotaService.check_mail(usage, add_storage_mb=quota_mb - now_mb)
                if quota_mb > now_mb:
                    await self._make_room(
                        username.split("@", 1)[-1], usage, add_storage_mb=quota_mb - now_mb
                    )
            await self.client.edit_mailbox(
                username, quota_mb=quota_mb, name=name, active=active, password=password
            )

    async def delete_mailbox_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, username: str
    ) -> None:
        self._require_actions()
        await self._ensure_mailbox_access(session, tenant_id, username)
        await self.client.delete_mailbox(username)
        # Cross-tenant cleanup: the provider mailbox is gone for everyone.
        await session.execute(
            delete(TenantResource).where(
                TenantResource.provider == PROVIDER_MAILCOW,
                TenantResource.resource_type == RESOURCE_TYPE_MAILBOX,
                TenantResource.external_id == username,
            )
        )

    # ── Aliases ─────────────────────────────────────────────────────────────

    async def create_alias_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, *, address: str, goto: str
    ) -> None:
        self._require_actions()
        domain = address.split("@", 1)[-1] if "@" in address else ""
        if not domain:
            raise ProviderAPIError(
                service="Mailcow", message="Alias address must contain a domain.", status_code=422
            )
        await self._ensure_domain_access(session, tenant_id, domain)
        await self.client.create_alias(address, goto)

    async def delete_alias_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, alias_id: int
    ) -> str:
        self._require_actions()
        # list_aliases degrades to [] when unconfigured, which would masquerade as
        # a 404 here — surface the real 503 first (dormancy contract: writes 503).
        if not self.client.is_configured():
            raise ProviderAPIError(
                service="Mailcow", message="Mailcow is not configured.", status_code=503
            )
        aliases = await self.client.list_aliases(refresh=True)
        match = next((alias for alias in aliases if alias.id == alias_id), None)
        if match is None or not await self._domain_accessible(session, tenant_id, match.domain):
            raise ProviderAPIError(
                service="Mailcow", message="Alias not found.", status_code=404
            )
        await self.client.delete_alias(alias_id)
        return match.address

    # ── App passwords (per-mailbox IMAP/SMTP credentials) ────────────────────

    async def list_app_passwords_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, username: str
    ) -> list[MailcowAppPassword]:
        await self._ensure_mailbox_access(session, tenant_id, username)
        return await self.client.list_app_passwords(username)

    async def create_app_password_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, username: str, *, app_name: str
    ) -> dict[str, str]:
        """Create a purpose-scoped credential and return its plaintext ONCE.
        mailcow never echoes the secret back, so this response is the only place
        it's visible — the caller must show-and-forget it."""
        self._require_actions()
        await self._ensure_mailbox_access(session, tenant_id, username)
        name = app_name.strip() or "Tetra app password"
        password = generate_password()
        await self.client.create_app_password(username, app_name=name, password=password)
        return {"app_name": name, "password": password}

    async def delete_app_password_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, username: str, app_passwd_id: int
    ) -> None:
        self._require_actions()
        await self._ensure_mailbox_access(session, tenant_id, username)
        # Confirm the id actually belongs to THIS mailbox before deleting — the id
        # space is global, so scoping by mailbox is what prevents cross-mailbox deletes.
        existing = await self.client.list_app_passwords(username)
        if not any(item.id == app_passwd_id for item in existing):
            raise ProviderAPIError(
                service="Mailcow", message="App password not found.", status_code=404
            )
        await self.client.delete_app_password(app_passwd_id)

    # ── Quarantine (held spam/rejected mail) ─────────────────────────────────

    async def _accessible_mail_scope(
        self, session: AsyncSession, tenant_id: str | None
    ) -> tuple[set[str], set[str]] | None:
        """(owned domains, owned mailboxes) for `tenant_id`, or None when
        unrestricted (platform scope). Used to scope quarantine by recipient.

        Derived from the authoritative TenantResource ownership rows — NOT from
        the live mailcow inventory (which could be stale/unconfigured and would
        wrongly narrow scope)."""
        if tenant_id is None:
            return None
        result = await session.execute(
            select(TenantResource.resource_type, TenantResource.external_id).where(
                TenantResource.tenant_id == tenant_id,
                TenantResource.provider == PROVIDER_MAILCOW,
                TenantResource.resource_type.in_(
                    [RESOURCE_TYPE_MAIL_DOMAIN, RESOURCE_TYPE_MAILBOX]
                ),
            )
        )
        domains: set[str] = set()
        mailboxes: set[str] = set()
        for rtype, external_id in result.all():
            if rtype == RESOURCE_TYPE_MAIL_DOMAIN:
                domains.add(external_id.strip().lower())
            else:
                mailboxes.add(external_id.strip().lower())
        return domains, mailboxes

    def _rcpt_in_scope(
        self, rcpt: str, scope: tuple[set[str], set[str]] | None
    ) -> bool:
        if scope is None:
            return True
        domains, mailboxes = scope
        rcpt = rcpt.strip().lower()
        if rcpt in mailboxes:
            return True
        return "@" in rcpt and rcpt.split("@", 1)[-1] in domains

    async def list_quarantine_for_tenant(
        self, session: AsyncSession, tenant_id: str | None
    ) -> list[MailcowQuarantineItem]:
        scope = await self._accessible_mail_scope(session, tenant_id)
        items = await self.client.list_quarantine()
        return [item for item in items if self._rcpt_in_scope(item.rcpt, scope)]

    async def _authorize_quarantine_ids(
        self, session: AsyncSession, tenant_id: str | None, ids: list[int]
    ) -> list[str]:
        """Every targeted id must resolve to an in-scope recipient — otherwise a
        tenant could release/delete another tenant's held mail by guessing ids."""
        scope = await self._accessible_mail_scope(session, tenant_id)
        by_id = {item.id: item for item in await self.client.list_quarantine()}
        for qid in ids:
            item = by_id.get(qid)
            if item is None or not self._rcpt_in_scope(item.rcpt, scope):
                raise ProviderAPIError(
                    service="Mailcow", message="Quarantine item not found.", status_code=404
                )
        return sorted({by_id[qid].rcpt.rsplit("@", 1)[-1].lower() for qid in ids})

    async def act_on_quarantine_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, *, ids: list[int], action: str
    ) -> list[str]:
        self._require_actions()
        if not ids:
            raise ProviderAPIError(
                service="Mailcow", message="No quarantine items selected.", status_code=422
            )
        domains = await self._authorize_quarantine_ids(session, tenant_id, ids)
        await self.client.act_on_quarantine(list(ids), action)
        return domains

    async def delete_quarantine_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, *, ids: list[int]
    ) -> list[str]:
        self._require_actions()
        if not ids:
            raise ProviderAPIError(
                service="Mailcow", message="No quarantine items selected.", status_code=422
            )
        domains = await self._authorize_quarantine_ids(session, tenant_id, ids)
        await self.client.delete_quarantine(list(ids))
        return domains

    # ── Relayhosts (platform-level ESP credentials) ─────────────────────────

    async def list_relayhosts(self) -> list[dict[str, Any]]:
        """Safe projection of sender-dependent transports — NEVER includes the
        password fields mailcow returns. Platform-admin only at the route."""
        hosts = await self.client.list_relayhosts()
        return [
            {
                "id": int(host.get("id") or 0),
                "hostname": str(host.get("hostname") or ""),
                "username": str(host.get("username") or ""),
                "active": str(host.get("active", "1")) in {"1", "true", "True"},
                "used_by_domains": str(host.get("used_by_domains") or ""),
            }
            for host in hosts
        ]

    async def create_relayhost(self, *, hostname: str, username: str, password: str) -> int:
        """Create a sender-dependent transport; returns its id (0 if undetectable).
        Platform-admin only — enforced at the route (the ESP credential is a
        platform secret, not tenant data)."""
        self._require_actions()
        await self.client.create_relayhost(hostname, username, password)
        try:
            hosts = await self.client.list_relayhosts()
        except ProviderAPIError:
            return 0
        for host in reversed(hosts):
            if str(host.get("hostname")) == hostname and str(host.get("username")) == username:
                return int(host.get("id") or 0)
        return 0

    # ── DNS automation ──────────────────────────────────────────────────────

    def _planned_records(
        self, domain: str, *, dkim_name: str, dkim_txt: str
    ) -> list[tuple[str, str, str, int | None]]:
        planned: list[tuple[str, str, str, int | None]] = []
        if self.mail_hostname:
            planned.append(("MX", domain, self.mail_hostname, 10))
        planned.append(("TXT", domain, self.spf_record, None))
        if dkim_txt:
            planned.append(("TXT", dkim_name, dkim_txt, None))
        planned.append(("TXT", f"_dmarc.{domain}", self.dmarc_record, None))
        return planned

    async def usage_for_tenant(self, session: AsyncSession, tenant_id: str | None) -> MailUsage:
        """The team's mail against its plan: its mailboxes, and the storage given to them."""
        _, mailboxes = await self.load_for_tenant(session, tenant_id, refresh=True)
        storage_mb = sum(m.quota_bytes for m in mailboxes) // (1024 * 1024)
        if not tenant_id:
            return MailUsage(len(mailboxes), 0, storage_mb, 0, unlimited=True)
        return await QuotaService(session, tenant_id).mail_usage(
            mailboxes_used=len(mailboxes), storage_mb_used=storage_mb
        )

    async def _dkim(self, domain: str) -> tuple[str, str]:
        dkim = await self.client.get_dkim(domain)
        txt = str(dkim.get("dkim_txt") or "")
        selector = str(dkim.get("dkim_selector") or "dkim")
        return (f"{selector}._domainkey.{domain}" if txt else ""), txt

    async def record_checks(
        self, session: AsyncSession, tenant_id: str | None, domain: str, *, zone_only: bool = False
    ) -> list[dict[str, Any]]:
        """What the domain needs in DNS against what it has: read from the team's own zone
        when Cloudflare keeps it, else from public DNS. With ``zone_only`` the zone must be
        read, or it raises 409 UNREADABLE: public DNS can't say what is in the zone."""
        dkim_name, dkim_txt = await self._dkim(domain)
        planned = self._planned_records(domain, dkim_name=dkim_name, dkim_txt=dkim_txt)
        in_zone: list[CloudflareDNSRecord] | None = None
        try:
            zone = await self.teams_zone(session, tenant_id, domain)
            if zone is not None:
                in_zone = await DnsService(self.request).client.list_dns_records(
                    zone.id, refresh=zone_only
                )
        except ProviderAPIError:
            zone, in_zone = None, None
        if zone_only and in_zone is None:
            raise ProviderAPIError(service="Cloudflare", message=UNREADABLE, status_code=409)
        checks = []
        for rtype, name, wanted, _priority in planned:
            answers: list[str] | None
            if in_zone is not None:
                answers = _at(in_zone, rtype, name)
            else:
                try:
                    answers = await dns_lookup.look_up(rtype, name)
                except dns_lookup.DnsSilent:
                    answers = None
            checks.append(compare(rtype, name, wanted, answers))
        return checks

    async def domain_detail(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> dict[str, Any]:
        """One mail domain of the team: its mailboxes, aliases, DNS and the plan's use."""
        domain = domain.strip().lower()
        await self._ensure_domain_access(session, tenant_id, domain)
        domains, mailboxes = await self.load_for_tenant(session, tenant_id, refresh=True)
        found = next((d for d in domains if d.domain_name.lower() == domain), None)
        if found is None:
            raise ProviderAPIError(service="Mailcow", message="Mail domain not found.", status_code=404)
        aliases = await self.aliases_for_tenant(session, tenant_id, refresh=True)
        settings = get_settings()
        host = settings.mail_hostname
        return {
            "domain": domain,
            "active": found.active,
            "mailboxes": [m for m in mailboxes if m.domain.lower() == domain],
            "aliases": [a for a in aliases if a.domain.lower() == domain],
            "records": await self.record_checks(session, tenant_id, domain),
            "usage": await self.usage_for_tenant(session, tenant_id),
            "webmail_url": settings.mail_webmail_url,
            "client_settings": (
                {"imap_host": host, "imap_port": 993, "smtp_host": host, "smtp_ports": [465, 587]}
                if host else None
            ),
        }

    async def add_missing_records(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> tuple[str, list[dict[str, str]]]:
        """Add the records the domain is missing to the team's own zone. A different record
        already there is left as it is (see ``_to_leave``)."""
        domain = domain.strip().lower()
        await self._ensure_domain_access(session, tenant_id, domain)
        self._require_actions()
        if await self.teams_zone(session, tenant_id, domain) is None:
            raise ProviderAPIError(service="Cloudflare", message=NOT_KEPT_HERE, status_code=409)
        checks = await self.record_checks(session, tenant_id, domain, zone_only=True)
        dkim_name, dkim_txt = await self._dkim(domain)
        return await self._provision_mail_dns(
            session, tenant_id, domain, dkim_name=dkim_name, dkim_txt=dkim_txt,
            leave=_to_leave(checks),
        )

    async def teams_zone(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> CloudflareZone | None:
        return await DnsService(self.request).teams_zone(session, tenant_id, domain)

    async def domain_is_teams(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> bool:
        """Mail goes only on a domain the team has in Domains: a zone that is it or holds
        it, or a verified address with exactly that name. The platform's team needs none."""
        tenant_filter = TenantResourceFilter(session, tenant_id)
        if not tenant_id or await tenant_filter._is_platform_scope():
            return True
        verified = await session.scalar(
            select(Domain.id).where(
                Domain.tenant_id == tenant_id,
                Domain.hostname == domain,
                Domain.status == DOMAIN_VERIFIED,
            )
        )
        if verified is not None:
            return True
        try:
            return await self.teams_zone(session, tenant_id, domain) is not None
        except ProviderAPIError:
            return False

    async def setup_refusal(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> str:
        """Why mail can't be set up on this domain, or "" when it can. Never says who has it."""
        domain = domain.strip().lower()
        if not await self.domain_is_teams(session, tenant_id, domain):
            return NOT_YOURS
        if any(d.domain_name.lower() == domain for d in await self.client.list_domains(refresh=True)):
            return TAKEN
        return ""

    async def _provision_mail_dns(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        domain: str,
        *,
        dkim_name: str,
        dkim_txt: str,
        leave: dict[tuple[str, str], str] | None = None,
    ) -> tuple[str, list[dict[str, str]]]:
        """Create MX/SPF/DKIM/DMARC in the tenant's matching Cloudflare zone.

        ``leave`` names records not to create, by (type, name), with the reason reported.
        Without it the zone is read first; if it can't be, nothing is created.

        Entirely best-effort: every outcome is reported per record ("created" /
        "failed" / "skipped") and never fails the domain creation itself.
        """
        planned = self._planned_records(domain, dkim_name=dkim_name, dkim_txt=dkim_txt)

        def skipped(reason: str) -> tuple[str, list[dict[str, str]]]:
            return "", [
                {"name": name, "record_type": rtype, "status": "skipped", "detail": reason}
                for rtype, name, _content, _prio in planned
            ]

        dns = DnsService(self.request)
        if not dns.client.is_configured():
            return skipped("Cloudflare is not configured.")
        try:
            zone = await self.teams_zone(session, tenant_id, domain)
        except ProviderAPIError as exc:
            return skipped(f"Could not list zones: {exc}")
        if zone is None:
            return skipped("No matching Cloudflare zone.")
        if leave is None:
            try:
                in_zone = await dns.client.list_dns_records(zone.id, refresh=True)
            except ProviderAPIError:
                return skipped(UNREADABLE)
            leave = _to_leave([
                compare(rtype, name, content, _at(in_zone, rtype, name))
                for rtype, name, content, _prio in planned
            ])

        report: list[dict[str, str]] = []
        for rtype, name, content, priority in planned:
            if (rtype, name) in leave:
                report.append(
                    {"name": name, "record_type": rtype, "status": "skipped",
                     "detail": leave[(rtype, name)]}
                )
                continue
            try:
                await dns.create_record_for_tenant(
                    session, tenant_id, zone.id,
                    record_type=rtype, name=name, content=content, priority=priority,
                )
                report.append(
                    {"name": name, "record_type": rtype, "status": "created", "detail": ""}
                )
            except ProviderAPIError as exc:
                report.append(
                    {"name": name, "record_type": rtype, "status": "failed", "detail": str(exc)}
                )
        return zone.name, report
