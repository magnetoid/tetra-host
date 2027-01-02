"""Telling a team that one of its apps is attacked a lot, and the platform's own that nobody watches."""

from datetime import datetime

from sqlalchemy import func, select

from app.config import get_settings
from app.db import session_scope
from app.models import AdminUser, Attack, AttackNotice
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.services.notifications import ATTACKS, ATTACKS_UNWATCHED, NotificationService
from app.services.plugin_state import PluginStateService

MANY = 20
_HOUR = 3600
_DAY = 86_400


async def tell_of_attacks(new: list[Attack], now: datetime) -> None:
    """Once a day for each app. No address of anybody is in it."""
    at = int(now.timestamp())
    for team, project in sorted({(a.tenant_id, a.project) for a in new if a.tenant_id}):
        async with session_scope() as session:
            if not await PluginStateService(session, get_settings()).is_on("crowdsec", team):
                continue
            last_hour = await session.scalar(
                select(func.count()).select_from(Attack)
                .where(Attack.tenant_id == team, Attack.project == project, Attack.at > at - _HOUR)
            ) or 0
            told = await session.get(AttackNotice, project)
            if last_hour < MANY or (told is not None and told.at > at - _DAY):
                continue
            if told is None:
                session.add(AttackNotice(project=project, at=at))
            else:
                told.at = at
            await NotificationService(session).dispatch(team, ATTACKS, {"app": project, "attacks_last_hour": last_hour})


async def tell_unwatched(since: datetime) -> None:
    async with session_scope() as session:
        teams = (await session.scalars(
            select(AdminUser.tenant_id).where(
                AdminUser.role == ROLE_PLATFORM_ADMIN, AdminUser.is_active.is_(True)
            ).distinct()
        )).all()
        for team in teams:
            await NotificationService(session).dispatch(team, ATTACKS_UNWATCHED, {"since": since.isoformat()})
