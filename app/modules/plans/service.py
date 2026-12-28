"""PlanService — business logic for subscription plan management."""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Plan
from app.services.refusals import Refused

logger = logging.getLogger(__name__)

# The plan a team gets when it signs up.
DEFAULT_PLAN_KEY = "free"


class PlanRefused(Refused):
    """The plan can't be made or changed like this."""

    status_code = 422


class PlanInUse(Refused):
    """The plan can't be archived, because new teams start on it."""

    status_code = 409


def describe_changes(plan: Plan, fields: dict[str, object]) -> str:
    """What ``fields`` would change on ``plan``, for the audit log. Empty when nothing would."""
    changes = []
    for field, value in fields.items():
        before = getattr(plan, field)
        if value is None or value == before:
            continue
        changes.append(field if field == "description" else f"{field} {before} to {value}")
    return ", ".join(changes)


class PlanService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    async def list_plans(self, *, include_archived: bool = False) -> list[Plan]:
        stmt = select(Plan)
        if not include_archived:
            stmt = stmt.where(Plan.is_archived.is_(False))
        stmt = stmt.order_by(Plan.sort_order, Plan.name)
        return list((await self._session.scalars(stmt)).all())

    async def get_by_id(self, plan_id: str) -> Plan | None:
        return await self._session.get(Plan, plan_id)

    async def get_default(self) -> Plan | None:
        """Return the plan new teams start on."""
        return await self._session.scalar(select(Plan).where(Plan.key == DEFAULT_PLAN_KEY))

    # ------------------------------------------------------------------
    # Mutations
    # ------------------------------------------------------------------

    def _validate_coherence(self, max_apps: int, cpu_millicores: int, mem_mb: int) -> None:
        """Raise ValueError if per-app allocation would exceed plan totals."""
        settings = get_settings()
        required_cpu = max_apps * settings.default_app_cpu_millicores
        required_mem = max_apps * settings.default_app_mem_mb
        apps = "1 app needs" if max_apps == 1 else f"{max_apps} apps need"
        if required_cpu > cpu_millicores:
            raise PlanRefused(
                f"{apps} {required_cpu / 1000:g} vCPU, and this plan has {cpu_millicores / 1000:g}."
            )
        if required_mem > mem_mb:
            raise PlanRefused(
                f"{apps} {required_mem} MB of memory, and this plan has {mem_mb} MB."
            )

    async def create(
        self,
        *,
        key: str,
        name: str,
        description: str = "",
        price_cents: int = 0,
        currency: str = "usd",
        max_apps: int,
        max_domains: int,
        cpu_millicores: int,
        mem_mb: int,
        disk_mb: int,
        sort_order: int = 0,
        max_mailboxes: int = 0,
        mail_storage_mb: int = 0,
    ) -> Plan:
        self._validate_coherence(max_apps, cpu_millicores, mem_mb)
        key = key.strip().lower()
        if await self._session.scalar(select(Plan.id).where(Plan.key == key)) is not None:
            raise PlanRefused(f"There is already a plan with the key {key}.")
        plan = Plan(
            key=key,
            name=name.strip(),
            description=description.strip(),
            price_cents=price_cents,
            currency=currency.strip().lower(),
            max_apps=max_apps,
            max_domains=max_domains,
            max_mailboxes=max_mailboxes,
            mail_storage_mb=mail_storage_mb,
            cpu_millicores=cpu_millicores,
            mem_mb=mem_mb,
            disk_mb=disk_mb,
            sort_order=sort_order,
        )
        self._session.add(plan)
        await self._session.flush()
        await self._session.refresh(plan)
        logger.info("plan '%s' created (%s)", plan.key, plan.id)
        return plan

    async def update(self, plan_id: str, **fields: object) -> Plan | None:
        plan = await self.get_by_id(plan_id)
        if plan is None:
            return None

        # Apply only the fields provided (partial update).
        for field, value in fields.items():
            if value is not None:
                setattr(plan, field, value)

        # Re-validate coherence with the (possibly updated) values.
        self._validate_coherence(plan.max_apps, plan.cpu_millicores, plan.mem_mb)

        await self._session.flush()
        await self._session.refresh(plan)
        logger.info("plan '%s' updated (%d field(s))", plan.key, len(fields))
        return plan

    async def archive(self, plan_id: str) -> Plan | None:
        plan = await self.get_by_id(plan_id)
        if plan is None:
            return None
        if plan.key == DEFAULT_PLAN_KEY:
            raise PlanInUse("New teams start on this plan, so it can't be archived.")
        plan.is_archived = True
        await self._session.flush()
        await self._session.refresh(plan)
        logger.info("plan '%s' archived", plan.key)
        return plan
