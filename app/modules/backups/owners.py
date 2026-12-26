"""Whose a mailbox is: of the team that it was given to, or else of its domain's."""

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


@dataclass(frozen=True, slots=True)
class Owners:
    # By domain and by address, in small letters.
    teams: dict[str, str]
    platform: frozenset[str]

    def of_domain(self, address: str) -> str:
        return self.teams.get(address.lower().rpartition("@")[2], "")

    def of(self, address: str) -> str:
        """A mailbox may be a team's although the domain isn't. One that a platform admin made in
        a team's domain is that team's."""
        own, domains = self.teams.get(address.lower(), ""), self.of_domain(address)
        return domains if domains and own in self.platform else own or domains

    def changed(self, held: BackupMailbox) -> bool:
        """Whether it was another team's in that backup. The platform's own mail may follow a
        domain that it gave to a team."""
        now = self.of(held.address)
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
