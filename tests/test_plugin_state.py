"""Which plugins are on: the server setting, the platform's switches and a team's switches."""

import asyncio
import logging

import pytest
from sqlalchemy import inspect, select, text

from app.config import Settings
from app.db import close_db, init_db, session_scope
from app.models import AdminUser, AuditEvent, PluginSwitch, Tenant
from app.plugins import Contributes, Item, Plugin, PluginMeta, registry
from app.services import plugin_state
from app.services.plugin_state import (
    PLATFORM,
    PluginStateService,
    PluginSwitchError,
    warn_about_ignored_keys,
)

ACME, OTHER = "tenant-acme", "tenant-other"
# On only once a platform admin says so.
STARTS_OFF = ["previews"]


def run(scenario, *, disabled: str = ""):
    """Run ``scenario(service, actor)`` on a fresh database with two teams."""

    async def go():
        await init_db()
        async with session_scope() as session:
            session.add_all(
                [Tenant(id=ACME, name="Acme", slug="acme"), Tenant(id=OTHER, name="Other", slug="other")]
            )
            await session.flush()
            actor = AdminUser(
                tenant_id=ACME, email="owner@acme.example", full_name="Owner", password_hash="x"
            )
            session.add(actor)
        async with session_scope() as session:
            service = PluginStateService(session, Settings(plugins_disabled=disabled))
            return await scenario(service, actor)

    async def go_and_close():
        try:
            return await go()
        finally:
            await close_db()

    return asyncio.run(go_and_close())


async def refusal(switching) -> tuple[int, str]:
    with pytest.raises(PluginSwitchError) as caught:
        await switching
    return caught.value.status_code, caught.value.message


@pytest.fixture
def pair(monkeypatch):
    """Two plugins of which one needs the other. None of the panel's own does today."""
    stock, shop = PluginMeta("stock", "Stock", ""), PluginMeta("shop", "Shop", "", requires=("stock",))
    monkeypatch.setattr(registry, "_plugins", [*registry.plugins(), Plugin(stock), Plugin(shop)])


def state(views) -> dict[str, bool]:
    return {view.meta.key: view.enabled for view in views}


def test_everything_is_on_without_rows():
    async def scenario(service, actor):
        team, platform = await service.for_team(ACME), await service.for_platform()
        assert all(state(team).values())
        assert [key for key, on in state(platform).items() if not on] == STARTS_OFF
        assert "importers" not in state(team) and "importers" in state(platform)
        assert "core" not in state(platform)

    run(scenario)


def test_a_team_switch_reaches_only_that_team():
    async def scenario(service, actor):
        await service.switch("uptime", enabled=False, tenant_id=ACME, actor=actor)
        assert state(await service.for_team(ACME))["uptime"] is False
        assert await service.is_on("uptime", ACME) is False
        assert state(await service.for_team(OTHER))["uptime"] is True
        assert state(await service.for_platform())["uptime"] is True

    run(scenario)


def test_the_platform_switch_reaches_every_team():
    async def scenario(service, actor):
        await service.switch("uptime", enabled=False, tenant_id=PLATFORM, actor=actor)
        for tenant in (ACME, OTHER):
            assert await service.is_on("uptime", tenant) is False
            assert "uptime" not in state(await service.for_team(tenant))
            assert await refusal(
                service.switch("uptime", enabled=True, tenant_id=tenant, actor=actor)
            ) == (404, "Plugin not found.")

    run(scenario)


def test_a_plugin_is_off_when_one_it_needs_is_off(pair):
    async def scenario(service, actor):
        service.session.add(PluginSwitch(plugin_key="stock", enabled=False))
        await service.session.flush()
        assert await service.is_on("shop", ACME) is False

    run(scenario)


def test_switching_off_names_what_needs_it(pair):
    async def scenario(service, actor):
        assert await refusal(
            service.switch("stock", enabled=False, tenant_id=ACME, actor=actor)
        ) == (409, "Shop needs Stock.")
        assert await service.is_on("stock", ACME)
        await service.switch("stock", enabled=False, tenant_id=ACME, actor=actor, together=["shop"])
        now = state(await service.for_team(ACME))
        assert (now["stock"], now["shop"]) == (False, False)

    run(scenario)


def test_switching_on_needs_what_it_needs(pair):
    async def scenario(service, actor):
        await service.switch("stock", enabled=False, tenant_id=ACME, actor=actor, together=["shop"])
        assert await refusal(
            service.switch("shop", enabled=True, tenant_id=ACME, actor=actor)
        ) == (409, "Shop needs Stock.")
        await service.switch("stock", enabled=True, tenant_id=ACME, actor=actor)
        await service.switch("shop", enabled=True, tenant_id=ACME, actor=actor)
        assert await service.is_on("shop", ACME)

    run(scenario)


@pytest.mark.parametrize("level", [ACME, PLATFORM])
def test_the_core_stays_on(level):
    async def scenario(service, actor):
        assert await refusal(
            service.switch("core", enabled=False, tenant_id=level, actor=actor)
        ) == (409, "The core can't be switched off.")
        assert await service.is_on("core", ACME)

    run(scenario, disabled="core")


def test_an_unknown_plugin_is_not_found():
    async def scenario(service, actor):
        for level in (ACME, PLATFORM):
            assert await refusal(
                service.switch("nope", enabled=False, tenant_id=level, actor=actor)
            ) == (404, "Plugin not found.")
        assert await service.is_on("nope", ACME) is False

    run(scenario)


def test_a_team_cannot_switch_a_plugin_for_platform_admins():
    async def scenario(service, actor):
        assert await refusal(
            service.switch("importers", enabled=False, tenant_id=ACME, actor=actor)
        ) == (404, "Plugin not found.")

    run(scenario)


def test_changes_are_in_the_audit_log_once(pair):
    async def scenario(service, actor):
        for _ in range(2):
            await service.switch(
                "stock", enabled=False, tenant_id=ACME, actor=actor, together=["shop"]
            )
        await service.switch("uptime", enabled=False, tenant_id=PLATFORM, actor=actor)
        await service.switch("uptime", enabled=True, tenant_id=PLATFORM, actor=actor)
        events = (await service.session.scalars(select(AuditEvent))).all()
        assert sorted((e.action, e.target, e.actor_email) for e in events) == [
            ("plugin.switch_off", "acme/shop", "owner@acme.example"),
            ("plugin.switch_off", "acme/stock", "owner@acme.example"),
            ("plugin.switch_off", "platform/uptime", "owner@acme.example"),
            ("plugin.switch_on", "platform/uptime", "owner@acme.example"),
        ]
        row = await service.session.scalar(
            select(PluginSwitch).where(PluginSwitch.plugin_key == "shop")
        )
        assert row.changed_by == "owner@acme.example" and row.changed_at is not None

    run(scenario)


def test_the_server_setting_wins_and_is_locked():
    async def scenario(service, actor):
        uptime = next(v for v in await service.for_platform() if v.meta.key == "uptime")
        assert (uptime.enabled, uptime.locked) == (False, True)
        assert await service.is_on("uptime", ACME) is False
        assert await refusal(
            service.switch("uptime", enabled=True, tenant_id=PLATFORM, actor=actor)
        ) == (409, "Switched off in the server's settings (PLUGINS_DISABLED).")
        assert [v.meta.key for v in await service.for_platform() if v.locked] == ["uptime"]

    run(scenario, disabled="uptime")


def test_unknown_names_in_the_server_setting_are_logged_and_ignored(caplog, monkeypatch):
    # Alembic's logging setup, which other tests run in this process, switches loggers off.
    monkeypatch.setattr(plugin_state.logger, "disabled", False)
    settings = Settings(plugins_disabled=" uptme, core ,Cron,")
    with caplog.at_level(logging.WARNING):
        warn_about_ignored_keys(settings)
    assert "core, uptme" in caplog.text and "cron" not in caplog.text

    async def scenario(service, actor):
        off = [key for key, on in state(await service.for_platform()).items() if not on]
        assert off == ["cron", *STARTS_OFF]
        assert await service.is_on("core", ACME)

    run(scenario, disabled=" uptme, core ,Cron,")


def test_domains_and_mail_stay_on_whatever_was_switched_off_before():
    """They could be switched off once, and those rows may still be there."""
    async def scenario(service, actor):
        service.session.add_all(PluginSwitch(plugin_key=key, enabled=False) for key in ("domains", "mail"))
        await service.session.flush()
        assert await service.is_on("domains", ACME) and await service.is_on("mail", ACME)
        for key in ("domains", "mail"):
            assert (await refusal(service.switch(key, enabled=False, tenant_id=ACME, actor=actor)))[1] == (
                "The core can't be switched off."
            )

    run(scenario, disabled="mail")


def test_a_row_for_a_removed_plugin_is_ignored():
    async def scenario(service, actor):
        service.session.add(PluginSwitch(plugin_key="gone", enabled=False))
        await service.session.flush()
        platform = state(await service.for_platform())
        assert "gone" not in platform
        assert [key for key, on in platform.items() if not on] == STARTS_OFF

    run(scenario)


def test_two_people_switching_at_once_leave_one_row(monkeypatch):
    read = PluginStateService._row
    beaten = False

    async def row(self, key, tenant_id):
        """Somebody else adds the row right after the first look."""
        nonlocal beaten
        found = await read(self, key, tenant_id)
        if not beaten:
            beaten = True
            async with session_scope() as theirs:
                theirs.add(PluginSwitch(plugin_key=key, tenant_id=tenant_id, enabled=True, changed_by="them"))
        return found

    monkeypatch.setattr(PluginStateService, "_row", row)

    async def scenario(service, actor):
        await service.switch("errors", enabled=False, tenant_id=ACME, actor=actor)
        await service.session.commit()
        rows = (await service.session.scalars(select(PluginSwitch))).all()
        assert [(r.plugin_key, r.enabled, r.changed_by) for r in rows] == [
            ("errors", False, "owner@acme.example")
        ]

    run(scenario)


def test_items_are_sorted_and_only_for_who_may_see_them(monkeypatch):
    shop = PluginMeta(
        "shop", "Shop", "",
        contributes=Contributes(
            new_items=(Item("shop.first", "First", 1), Item("shop.owners", "Owners", 2, roles=("owner",)))
        ),
    )
    monkeypatch.setattr(registry, "_plugins", [*registry.plugins(), Plugin(shop)])

    async def scenario(service, actor):
        owner, member = await service.items(ACME, "owner"), await service.items(ACME, "member")
        assert [i.id for i in owner["new_items"]][:3] == ["shop.first", "shop.owners", "core.project"]
        assert "shop.owners" not in [i.id for i in member["new_items"]]
        assert [i.label for i in owner["menu"]] == [
            "Projects", "Marketplace", "Domains", "Analytics", "Security", "Activity", "Usage", "Settings",
        ]
        await service.switch("analytics", enabled=False, tenant_id=ACME, actor=actor)
        menu = (await service.items(ACME, "owner"))["menu"]
        assert [i.label for i in menu] == [
            "Projects", "Marketplace", "Domains", "Security", "Activity", "Usage", "Settings",
        ]

    run(scenario)


def test_admin_items_follow_the_platform_not_the_team(monkeypatch):
    shop = PluginMeta(
        "shop", "Shop", "", contributes=Contributes(admin_sections=(Item("shop.plans", "Plans", 1),))
    )
    monkeypatch.setattr(registry, "_plugins", [*registry.plugins(), Plugin(shop)])

    async def scenario(service, actor):
        async def sections(role):
            return [i.id for i in (await service.items(ACME, role))["admin_sections"]]

        assert await sections("owner") == []
        await service.switch("shop", enabled=False, tenant_id=ACME, actor=actor)
        before = await sections("platform_admin")
        assert before[0] == "shop.plans" and before[-1] == "core.plugins"
        await service.switch("shop", enabled=False, tenant_id=PLATFORM, actor=actor)
        assert await sections("platform_admin") == before[1:]

    run(scenario)


def test_paused_lists_teams(pair):
    async def scenario(service, actor):
        assert (await service.paused("cron")).covers(ACME) is False
        await service.switch("cron", enabled=False, tenant_id=ACME, actor=actor)
        paused = await service.paused("cron")
        assert paused.covers(ACME) and not paused.covers(OTHER) and not paused.everywhere
        await service.switch("stock", enabled=False, tenant_id=OTHER, actor=actor, together=["shop"])
        assert (await service.paused("shop")).covers(OTHER)
        await service.switch("cron", enabled=False, tenant_id=PLATFORM, actor=actor)
        assert (await service.paused("cron")).covers(OTHER)

    run(scenario)


def test_the_migration_creates_the_table_and_can_run_twice(tmp_path):
    from alembic.config import Config
    from sqlalchemy import create_engine

    from alembic import command
    from app.db.session import _REPO_ROOT, ALEMBIC_INI

    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(_REPO_ROOT / "alembic"))
    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    for _ in range(2):  # the second time the table is already there, as after create_all
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
            config.attributes["connection"] = conn
            command.stamp(config, "0008_service_kinds")
            command.upgrade(config, "0009_plugin_state")
    with engine.connect() as conn:
        declared = {c.name for c in PluginSwitch.__table__.columns}
        assert {c["name"] for c in inspect(conn).get_columns("plugin_state")} == declared
        unique = inspect(conn).get_unique_constraints("plugin_state")
        assert [u["column_names"] for u in unique] == [["tenant_id", "plugin_key"]]


def test_the_core_lists_teams_for_platform_admins():
    async def scenario(service, actor):
        staff = await service.items(ACME, "platform_admin")
        owner = await service.items(ACME, "owner")
        return [item.id for item in staff["admin_sections"]], owner["admin_sections"]

    staff, owner = run(scenario)
    assert "core.accounts" in staff
    assert owner == []


def test_plans_leave_platform_admin_when_usage_is_off():
    async def scenario(service, actor):
        async def sections():
            return [i.id for i in (await service.items(ACME, "platform_admin"))["admin_sections"]]

        on = await sections()
        await service.switch("usage", enabled=False, tenant_id=PLATFORM, actor=actor)
        return on, await sections()

    on, off = run(scenario)
    assert "usage.plans" in on
    assert "core.accounts" in off
    assert not [item for item in off if item.startswith("usage.")]


@pytest.fixture
def starts_off(monkeypatch):
    item = Item("later.later", "Later", 1)
    meta = PluginMeta("later", "Later", "", starts_off=True, contributes=Contributes(admin_sections=(item,)))
    monkeypatch.setattr(registry, "_plugins", [*registry.plugins(), Plugin(meta)])


def test_a_plugin_that_starts_off_waits_for_the_platform(starts_off):
    async def scenario(service, actor):
        before = await service.is_on("later", PLATFORM), await service.is_on("later", ACME)
        # A team can't be first: to it, the plugin isn't there.
        refused = await refusal(service.switch("later", enabled=True, tenant_id=ACME, actor=actor))
        await service.switch("later", enabled=True, tenant_id=PLATFORM, actor=actor)
        on = await service.is_on("later", PLATFORM), await service.is_on("later", ACME)
        await service.switch("later", enabled=False, tenant_id=ACME, actor=actor)
        own = await service.is_on("later", ACME), await service.is_on("later", OTHER)
        await service.switch("later", enabled=False, tenant_id=PLATFORM, actor=actor)
        off = await service.is_on("later", OTHER)
        await service.switch("later", enabled=True, tenant_id=PLATFORM, actor=actor)
        return before, refused, on, own, off, await service.is_on("later", OTHER)

    assert run(scenario) == ((False, False), (404, "Plugin not found."), (True, True), (False, True), False, True)


def test_previews_are_for_platform_admins_who_switched_them_on():
    async def scenario(service, actor):
        def shown(items):
            return {i.id for place in items.values() for i in place if i.id.startswith("previews.")}

        before = shown(await service.items(ACME, "platform_admin"))
        await service.switch("previews", enabled=True, tenant_id=PLATFORM, actor=actor)
        everyone = [shown(await service.items(ACME, role)) for role in ("owner", "admin", "member")]
        return before, everyone, len(shown(await service.items(ACME, "platform_admin")))

    assert run(scenario) == (set(), [set(), set(), set()], 12)


def test_a_team_cant_switch_on_what_waits_for_the_platform(starts_off):
    async def scenario(service, actor):
        service.session.add(PluginSwitch(plugin_key="later", tenant_id=ACME, enabled=True))
        await service.session.flush()
        return await service.is_on("later", ACME)

    assert run(scenario) is False


def test_the_server_setting_wins_over_a_plugin_that_was_switched_on(starts_off):
    async def scenario(service, actor):
        service.session.add(PluginSwitch(plugin_key="later", tenant_id=PLATFORM, enabled=True))
        await service.session.flush()
        view = next(v for v in await service.for_platform() if v.meta.key == "later")
        return view.enabled, view.locked

    assert run(scenario, disabled="later") == (False, True)


def test_what_needs_a_plugin_that_starts_off_waits_with_it(starts_off, monkeypatch):
    needs = PluginMeta("needs", "Needs", "", requires=("later",))
    monkeypatch.setattr(registry, "_plugins", [*registry.plugins(), Plugin(needs)])

    async def scenario(service, actor):
        before = await service.is_on("needs", ACME), (await service.paused("needs")).everywhere
        refused = await refusal(service.switch("needs", enabled=True, tenant_id=PLATFORM, actor=actor))
        await service.switch("later", enabled=True, tenant_id=PLATFORM, actor=actor)
        return before, refused[1], await service.is_on("needs", ACME)

    assert run(scenario) == ((False, True), "Needs needs Later.", True)
