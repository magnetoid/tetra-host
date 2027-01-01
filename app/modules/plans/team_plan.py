"""Putting a team on another plan (platform admins)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, Plan, Tenant, TenantResource
from app.models.tenant import TENANT_REJECTED
from app.models.tenant_resource import PROVIDER_MAILCOW, RESOURCE_TYPE_MAIL_DOMAIN
from app.modules.mail.service import MailService
from app.modules.plans.service import PlanRefused, PlanService
from app.services.audit import record
from app.services.http import ProviderAPIError
from app.services.quota import QuotaService, format_gb
from app.services.refusals import Refused


class PlanTooSmall(Refused):
    """The team has more than the plan allows, or that couldn't be ruled out."""

    status_code = 409


def _counted(number: int, one: str, many: str, allowed: int) -> str:
    return f"{number} {one if number == 1 else many} ({allowed} allowed)"


class TeamPlanService:
    def __init__(self, session: AsyncSession, mail: MailService) -> None:
        self._session = session
        self._mail = mail

    async def change(
        self, admin: AdminUser, team: Tenant, plan_key: str, *, even_if_over: bool = False
    ) -> Plan:
        """Put ``team`` on the plan. A team over the new limits keeps what it has and can't add
        more, so that needs ``even_if_over``: without it, ``PlanTooSmall`` says what is over."""
        key = plan_key.strip().lower()
        plan = await self._session.scalar(select(Plan).where(Plan.key == key))
        if plan is None:
            raise PlanRefused(f"There is no plan with the key {key}.")
        if plan.id == team.plan_id:
            return plan
        if team.status == TENANT_REJECTED:
            raise PlanRefused("This team was rejected, so its plan can't be changed.")
        if plan.is_archived:
            raise PlanRefused(f"{plan.name} is archived. Choose another plan.")

        before = await self._current(team)
        problem = await self._too_small(team, before, plan)
        if problem and not even_if_over:
            raise PlanTooSmall(problem)

        team.plan_id = plan.id
        await self._session.flush()
        record(
            self._session, admin, "tenant.plan", team.slug,
            f"{before.key if before else 'no plan'} to {plan.key}"
            + (", over its limits" if problem else ""),
            account=team.id,
        )
        return plan

    async def _current(self, team: Tenant) -> Plan | None:
        """A team without a plan of its own has the limits of the one new teams start on."""
        own = await self._session.get(Plan, team.plan_id) if team.plan_id else None
        return own or await PlanService(self._session).get_default()

    async def _too_small(self, team: Tenant, before: Plan | None, plan: Plan) -> str:
        """What the team has more of than the plan allows, in words. Only what a plan stops counts:
        apps and mail."""
        if team.is_platform_scope:
            return ""
        over = []
        unknown = ""
        apps = (await QuotaService(self._session, team.id).usage())["apps"]
        if apps > plan.max_apps:
            over.append(_counted(apps, "app", "apps", plan.max_apps))

        if await self._has_mail(team):
            try:
                mail = await self._mail.usage_for_tenant(self._session, team.id)
            except ProviderAPIError:
                if (
                    before is None
                    or plan.max_mailboxes < before.max_mailboxes
                    or plan.mail_storage_mb < before.mail_storage_mb
                ):
                    unknown = (
                        f"The mail server didn't answer, so {team.name}'s mailboxes "
                        "couldn't be counted."
                    )
            else:
                if mail.mailboxes_used > plan.max_mailboxes:
                    over.append(
                        _counted(mail.mailboxes_used, "mailbox", "mailboxes", plan.max_mailboxes)
                    )
                if mail.storage_mb_used > plan.mail_storage_mb:
                    over.append(
                        f"{format_gb(mail.storage_mb_used)} of mail "
                        f"({format_gb(plan.mail_storage_mb)} allowed)"
                    )
        sentence = (
            f"{team.name} has more than {plan.name} allows: {', '.join(over)}. "
            "It would keep them, but couldn't add more."
            if over else ""
        )
        return " ".join(part for part in (sentence, unknown) if part)

    async def _has_mail(self, team: Tenant) -> bool:
        return await self._session.scalar(
            select(TenantResource.id).where(
                TenantResource.tenant_id == team.id,
                TenantResource.provider == PROVIDER_MAILCOW,
                TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN,
            ).limit(1)
        ) is not None
