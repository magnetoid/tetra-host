"""Whose a mailbox is."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant, TenantResource
from app.models.backup import BackupMailbox
from app.models.tenant_resource import (
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_MAIL_DOMAIN,
    RESOURCE_TYPE_MAILBOX,
)

# In a backup: it went from one team to another while it was copied, so it may have mail of both.
CHANGED_HANDS = "changed-hands"


@dataclass(frozen=True, slots=True)
class Owners:
    # By domain and by address, in small letters.
    teams: dict[str, str]
    platform: frozenset[str]

    def of_domain(self, address: str) -> str:
        return self.teams.get(address.lower().rpartition("@")[2], "")

    def of(self, address: str) -> str:
        """The team that has the domain has its mailboxes: a platform admin may have made one, or
        given the domain to another team since. One may be a team's in the platform's domain, or in
        one that is nobody's."""
        own, domains = self.teams.get(address.lower(), ""), self.of_domain(address)
        return domains if domains and domains not in self.platform else own or domains

    def changed(self, held: BackupMailbox) -> bool:
        """Whether it was another team's in that backup. The platform's own mail may follow a
        domain that it gave to a team."""
        now = self.of(held.address)
        if held.tenant_id == CHANGED_HANDS:
            return bool(now)
        return bool(now and held.tenant_id) and held.tenant_id not in {now, *self.platform}


async def owners(session: AsyncSession) -> Owners:
    rows = await session.execute(
        select(TenantResource.external_id, TenantResource.tenant_id).where(
            TenantResource.provider == PROVIDER_MAILCOW,
            TenantResource.resource_type.in_([RESOURCE_TYPE_MAIL_DOMAIN, RESOURCE_TYPE_MAILBOX]),
        )
    )
    return Owners(
        {name.lower(): team for name, team in rows.all()}, frozenset(await platform_teams(session))
    )


async def platform_teams(session: AsyncSession) -> list[str]:
    return list(await session.scalars(select(Tenant.id).where(Tenant.is_platform_scope.is_(True))))
