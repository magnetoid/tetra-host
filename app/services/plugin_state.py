"""Which plugins are on, and switching them.

A plugin is off for a team when the server's settings, the platform or the team switched it
off, or when a plugin it needs is off. No row means on, unless the plugin ``starts_off``. Everything that has to know asks this
file: the route guard, GraphQL, the old pages, the scheduler and the panel itself.
"""

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import AdminUser, AuditEvent, PluginSwitch, Tenant
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.plugins import PLACES, Item, PluginMeta, registry
from app.services.refusals import Refused

logger = logging.getLogger(__name__)

# The tenant_id of a switch that counts for every team.
PLATFORM = ""


@dataclass(frozen=True)
class PluginView:
    meta: PluginMeta
    enabled: bool
    # Off in the server's settings, so it can't be switched on here.
    locked: bool


@dataclass(frozen=True)
class Paused:
    """For whom a plugin's scheduled work stands still."""

    everywhere: bool
    teams: frozenset[str]

    def covers(self, tenant_id: str) -> bool:
        return self.everywhere or tenant_id in self.teams


class PluginSwitchError(Refused):
    """A switch that was refused. ``message`` is ready to show."""

    status_code = 409


class PluginDisabled(Exception):
    """Someone reached for a plugin that is off. ``message`` is ready to show."""

    def __init__(self, key: str, message: str) -> None:
        super().__init__(message)
        self.key = key
        self.message = message


def _needed(key: str) -> set[str]:
    """The plugin itself and everything it needs, directly or through another one."""
    seen: set[str] = set()
    waiting = [key]
    while waiting:
        current = waiting.pop()
        meta = registry.get(current)
        if current not in seen:
            seen.add(current)
            waiting += meta.requires if meta else ()
    return seen


def works(key: str, off: Collection[str]) -> bool:
    """Whether a plugin is on when those in ``off`` are switched off. The core always is."""
    meta = registry.get(key)
    if meta is None:
        return False
    if meta.core:
        return True
    return key not in off and all(works(needed, off) for needed in meta.requires)


def dependents(key: str, off: Collection[str]) -> list[PluginMeta]:
    """Plugins that are on now and would stop without ``key``."""
    without = {*off, key}
    return [
        meta
        for meta in registry.switchable()
        if meta.key != key and works(meta.key, off) and not works(meta.key, without)
    ]


def _off_by_server(settings: Settings) -> frozenset[str]:
    return settings.plugins_disabled_keys & {meta.key for meta in registry.switchable()}


def warn_about_ignored_keys(settings: Settings) -> None:
    """Called once at start: a typo in PLUGINS_DISABLED must not stop the server or go unnoticed."""
    ignored = settings.plugins_disabled_keys - _off_by_server(settings)
    if ignored:
        logger.warning(
            "PLUGINS_DISABLED names plugins that don't exist or can't be switched off, ignored: %s",
            ", ".join(sorted(ignored)),
        )


def _names(metas: Sequence[PluginMeta]) -> str:
    return " and ".join(meta.label for meta in metas)


class PluginStateService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    # ── Questions ────────────────────────────────────────────────────────
    async def off(self, tenant_id: str) -> frozenset[str]:
        """What is switched off for a team, at any level. ``PLATFORM``: for everyone."""
        rows = (
            await self.session.execute(
                select(PluginSwitch.plugin_key, PluginSwitch.tenant_id, PluginSwitch.enabled).where(
                    PluginSwitch.tenant_id.in_({PLATFORM, tenant_id})
                )
            )
        ).all()
        switched_on = {key for key, team, enabled in rows if enabled and team == PLATFORM}
        waiting = {meta.key for meta in registry.switchable() if meta.starts_off} - switched_on
        return _off_by_server(self.settings) | waiting | {key for key, _, enabled in rows if not enabled}

    async def is_on(self, key: str, tenant_id: str) -> bool:
        return works(key, await self.off(tenant_id))

    async def ensure_on(self, key: str, tenant_id: str) -> None:
        if await self.is_on(key, tenant_id):
            return
        meta = registry.get(key)
        label = meta.label if meta else key
        if await self.is_on(key, PLATFORM):
            raise PluginDisabled(
                key,
                f"{label} is switched off. A platform admin can switch it on.",
            )
        raise PluginDisabled(key, f"{label} isn't available here.")

    async def for_team(self, tenant_id: str) -> list[PluginView]:
        """The plugins a team may switch: those the platform offers."""
        everywhere, here = await self.off(PLATFORM), await self.off(tenant_id)
        return [
            PluginView(meta, works(meta.key, here), locked=False)
            for meta in registry.switchable()
            if meta.audience == "team" and works(meta.key, everywhere)
        ]

    async def for_platform(self) -> list[PluginView]:
        off, locked = await self.off(PLATFORM), _off_by_server(self.settings)
        return [
            PluginView(meta, works(meta.key, off), locked=meta.key in locked)
            for meta in registry.switchable()
        ]

    async def keys_on(self, tenant_id: str, role: str) -> list[str]:
        """The plugins that work for this person."""
        views = await self.for_team(tenant_id)
        if role == ROLE_PLATFORM_ADMIN:
            views += [v for v in await self.for_platform() if v.meta.audience == "platform_admin"]
        return [view.meta.key for view in views if view.enabled]

    async def items(self, tenant_id: str, role: str, *, limited: bool = False) -> dict[str, list[Item]]:
        """What the panel shows this person, by place."""
        everywhere, here = await self.off(PLATFORM), await self.off(tenant_id)
        is_platform_admin = role == ROLE_PLATFORM_ADMIN

        def visible(meta: PluginMeta, place: str) -> bool:
            # Platform work doesn't depend on what the admin's own team switched off.
            if place == "admin_sections" or meta.audience == "platform_admin":
                return is_platform_admin and works(meta.key, everywhere)
            return works(meta.key, here)

        metas = [plugin.meta for plugin in registry.plugins()]
        return {
            place: sorted(
                (
                    item
                    for meta in metas
                    if visible(meta, place)
                    for item in getattr(meta.contributes, place)
                    if (not item.roles or role in item.roles) and (item.for_limited or not limited)
                ),
                key=lambda item: item.order,
            )
            for place in PLACES
        }

    async def paused(self, key: str) -> Paused:
        teams = await self.session.scalars(
            select(PluginSwitch.tenant_id).where(
                PluginSwitch.plugin_key.in_(_needed(key)),
                PluginSwitch.tenant_id != PLATFORM,
                PluginSwitch.enabled.is_(False),
            )
        )
        return Paused(
            everywhere=not await self.is_on(key, PLATFORM), teams=frozenset(teams)
        )

    # ── Switching ────────────────────────────────────────────────────────
    async def switch(
        self,
        key: str,
        *,
        enabled: bool,
        tenant_id: str,
        actor: AdminUser,
        together: Sequence[str] = (),
    ) -> None:
        """Switch a plugin for a team, or for everyone with ``PLATFORM``.

        Others that can't work without it must be named in ``together``, so that nobody
        switches something off without having been told.
        """
        meta = registry.get(key)
        if meta is not None and meta.core:
            raise PluginSwitchError("The core can't be switched off.")
        offered = await (self.for_platform() if tenant_id == PLATFORM else self.for_team(tenant_id))
        view = next((v for v in offered if v.meta.key == key), None)
        if meta is None or view is None:
            raise PluginSwitchError("Plugin not found.", status_code=404)
        if view.enabled == enabled:
            return

        off = await self.off(tenant_id)
        changing = [meta]
        if enabled:
            if view.locked:
                raise PluginSwitchError("Switched off in the server's settings (PLUGINS_DISABLED).")
            missing = [needed for k in meta.requires if (needed := registry.get(k)) and not works(k, off)]
            if missing:
                raise PluginSwitchError(f"{meta.label} needs {_names(missing)}.")
        else:
            others = dependents(key, off)
            unnamed = [other for other in others if other.key not in together]
            if unnamed:
                verb = "needs" if len(unnamed) == 1 else "need"
                raise PluginSwitchError(f"{_names(unnamed)} {verb} {meta.label}.")
            changing += others

        scope = "platform"
        if tenant_id != PLATFORM:
            tenant = await self.session.get(Tenant, tenant_id)
            scope = tenant.slug if tenant else tenant_id
        for changed in changing:
            await self._write(changed.key, tenant_id, enabled, actor.email)
            self.session.add(
                AuditEvent(
                    tenant_id=actor.tenant_id if tenant_id == PLATFORM else tenant_id,
                    actor_email=actor.email,
                    action="plugin.switch_on" if enabled else "plugin.switch_off",
                    target=f"{scope}/{changed.key}",
                )
            )
        await self.session.flush()

    async def _row(self, key: str, tenant_id: str) -> PluginSwitch | None:
        return await self.session.scalar(
            select(PluginSwitch).where(
                PluginSwitch.plugin_key == key, PluginSwitch.tenant_id == tenant_id
            )
        )

    async def _write(self, key: str, tenant_id: str, enabled: bool, changed_by: str) -> None:
        row = await self._row(key, tenant_id)
        if row is None:
            try:
                async with self.session.begin_nested():
                    self.session.add(
                        PluginSwitch(
                            plugin_key=key, tenant_id=tenant_id, enabled=enabled, changed_by=changed_by
                        )
                    )
                return
            except IntegrityError:
                # Somebody else switched it at the same moment. The last change wins.
                row = await self._row(key, tenant_id)
                if row is None:
                    raise
        row.enabled = enabled
        row.changed_by = changed_by
        await self.session.flush()
