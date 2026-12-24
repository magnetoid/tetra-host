"""What teams set for their plugins. Which settings there are is in each plugin's manifest."""

import re
from ipaddress import ip_network

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, PluginSettings
from app.plugins import Setting, registry
from app.services.audit import record

_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
MOST_ADDRESSES = 50


class PluginSettingError(Exception):
    """A value that was refused. ``message`` is ready to show."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _settings_of(key: str) -> tuple[Setting, ...]:
    meta = registry.get(key)
    return meta.settings if meta else ()


async def plugin_settings(session: AsyncSession, key: str, tenant_id: str | None) -> dict[str, str]:
    """All of a plugin's settings for a team, with the usual value where it set none."""
    row = await session.get(PluginSettings, (tenant_id, key)) if tenant_id else None
    chosen = row.values if row else {}
    return {s.key: str(chosen.get(s.key, s.default)) for s in _settings_of(key)}


def _clean(setting: Setting, value: str) -> str:
    value = value.strip()
    if setting.kind == "choice":
        if value not in {c.value for c in setting.choices}:
            raise PluginSettingError(f"{setting.label}: choose one of the options.")
    elif setting.kind == "number":
        if not re.fullmatch(r"[0-9]{1,9}", value) or not setting.least <= int(value) <= setting.most:
            raise PluginSettingError(
                f"{setting.label}: enter a whole number from {setting.least} to {setting.most}."
            )
        return str(int(value))
    elif setting.kind == "time":
        if not _TIME.fullmatch(value):
            raise PluginSettingError(f"{setting.label}: enter a time such as 03:00.")
    else:
        return ", ".join(_addresses(setting, value))
    return value


def _addresses(setting: Setting, value: str) -> list[str]:
    found: list[str] = []
    for part in filter(None, re.split(r"[\s,;]+", value)):
        try:
            network = ip_network(part, strict=False)
        except ValueError as exc:
            raise PluginSettingError(f"{setting.label}: {part[:60]} isn't an IP address.") from exc
        name = str(network.network_address) if network.num_addresses == 1 else str(network)
        if name not in found:
            found.append(name)
    if len(found) > MOST_ADDRESSES:
        raise PluginSettingError(f"{setting.label}: enter at most {MOST_ADDRESSES} addresses.")
    return found


async def change_plugin_settings(
    session: AsyncSession, actor: AdminUser, key: str, changes: dict[str, str]
) -> dict[str, str]:
    """Set some of a plugin's settings for the person's team. Answers all of them."""
    known = {s.key: s for s in _settings_of(key)}
    if unknown := [name for name in changes if name not in known]:
        raise PluginSettingError(f"There is no setting called {unknown[0][:60]}.")
    clean = {name: _clean(known[name], value) for name, value in changes.items()}
    tenant_id = actor.tenant_id
    before = await plugin_settings(session, key, tenant_id)
    changed = {name: value for name, value in clean.items() if before[name] != value}
    if not changed:
        return before
    row = await session.get(PluginSettings, (tenant_id, key), with_for_update=True)
    if row is None:
        try:
            async with session.begin_nested():
                session.add(PluginSettings(tenant_id=tenant_id, plugin_key=key, values=changed))
        except IntegrityError:
            # Somebody else set something at the same moment.
            row = await session.get(PluginSettings, (tenant_id, key), populate_existing=True)
            assert row is not None
    if row is not None:
        # A new dict: a change inside the old one isn't noticed.
        row.values = {**row.values, **changed}
    await session.flush()
    record(
        session, actor, "plugin.settings", f"{tenant_id}/{key}",
        ", ".join(f"{known[name].label}: {value or 'none'}" for name, value in changed.items())[:480],
    )
    return await plugin_settings(session, key, tenant_id)
