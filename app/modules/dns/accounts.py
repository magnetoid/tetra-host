"""Choosing which of Cloudflare's accounts the panel uses. For platform admins."""

from fastapi import Request
from sqlalchemy import delete
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, UnusedCloudflareAccount
from app.modules.dns.schemas import CloudflareAccount, CloudflareAccounts
from app.modules.dns.service import DnsService
from app.services.audit import record
from app.services.cloudflare_accounts import forget_unused, unused_accounts, zones_in_use
from app.services.mailcow import MailcowClient
from app.services.refusals import Refused
from app.times import utc_now


class NoSuchAccount(Refused):
    status_code = 404


class CloudflareAccountsService:
    def __init__(self, request: Request, session: AsyncSession, admin: AdminUser) -> None:
        self.client = DnsService(request).client
        self.cache = request.app.state.cache
        self.mailcow = MailcowClient.from_settings(http_client=request.app.state.http_client, cache=self.cache)
        self.session = session
        self.admin = admin

    async def show(self) -> CloudflareAccounts:
        """Those with at least one domain: the token may not be allowed to list the others."""
        zones = await self.client.all_zones(refresh=True)
        unused = await unused_accounts(self.session)
        used = await zones_in_use(self.session, zones, self.mailcow)
        found: dict[str, CloudflareAccount] = {}
        for zone in zones:
            account = found.setdefault(zone.account_id, CloudflareAccount(
                id=zone.account_id, name=zone.account_name or zone.account_id, domains=0, in_use=None if used is None else 0,
                on=zone.account_id not in unused,
            ))
            account.domains += 1
            if used is not None:
                account.in_use += zone.id in used
        return CloudflareAccounts(
            configured=self.client.is_configured(), accounts=sorted(found.values(), key=lambda a: a.name.lower())
        )

    async def switch(self, account_id: str, *, on: bool) -> CloudflareAccounts:
        now = await self.show()
        account = next((a for a in now.accounts if a.id == account_id), None)
        if account is None:
            raise NoSuchAccount("Cloudflare doesn't show an account like that.")
        if await self._change(account_id, on=on):
            record(self.session, self.admin, "dns.account", account.name, "on" if on else "off")
            # Saved first, or somebody who asks in between has the old choice kept again.
            await self.session.commit()
            await forget_unused(self.cache)
        account.on = on
        return now

    async def _change(self, account_id: str, *, on: bool) -> bool:
        """Whether it was the other way before."""
        if on:
            done = await self.session.execute(
                delete(UnusedCloudflareAccount).where(UnusedCloudflareAccount.account_id == account_id)
            )
        else:
            dialect = sqlite if self.session.get_bind().dialect.name == "sqlite" else postgresql
            done = await self.session.execute(
                dialect.insert(UnusedCloudflareAccount)
                .values(account_id=account_id, created_at=utc_now())
                .on_conflict_do_nothing(index_elements=["account_id"])
            )
        return done.rowcount > 0
