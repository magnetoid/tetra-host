"""What every plugin declares: the rules, and the copy the console is built and tested with."""

import json
import os
from dataclasses import asdict
from pathlib import Path

import pytest

import app.main  # noqa: F401  (loads the plugins)
from app.plugins import Contributes, Item, PluginMeta, problems, registry

CONSOLE_COPY = Path(__file__).parents[1] / "apps/console/src/sample/manifests.json"


def shop(**fields) -> PluginMeta:
    return PluginMeta("shop", "Shop", "", **fields)


def test_every_manifest_follows_the_rules():
    assert problems([p.meta for p in registry.plugins()]) == []


@pytest.mark.parametrize(
    ("meta", "problem"),
    [
        (
            shop(contributes=Contributes(menu=(Item("shop.shop", "Shop", 1),))),
            "shop may not add to the menu",
        ),
        (
            shop(contributes=Contributes(new_items=(Item("mail.box", "Box", 1),))),
            "mail.box doesn't start with shop.",
        ),
        (shop(requires=("nope",)), "shop needs nope, which doesn't exist"),
        (
            shop(contributes=Contributes(new_items=(Item("shop.a", "A", 1, roles=("boss",)),))),
            "shop.a names an unknown role: boss",
        ),
    ],
)
def test_a_broken_manifest_is_named(meta, problem):
    assert problems([meta]) == [problem]


def test_two_items_cannot_share_an_address():
    metas = [
        PluginMeta(key, key, "", contributes=Contributes(new_items=(Item(f"{key}.x", "X", 1),)))
        for key in ("shop", "store")
    ]
    assert problems(metas) == ["new_items has two items at x"]


def test_service_page_segment_is_not_a_tab():
    """A service's page lives at /projects/{project}/{segment}/{id}, beside the project's tabs."""
    metas = [
        PluginMeta("core", "Core", "", contributes=Contributes(project_tabs=(Item("core.logs", "Logs", 1),))),
        shop(contributes=Contributes(service_pages=(Item("shop.logs", "Shop", 1, kind="app"),))),
    ]
    assert problems(metas) == ["shop.logs is at the address of a project tab"]


def test_service_page_names_its_kind():
    page = Item("shop.shops", "Shop", 1)
    assert problems([shop(contributes=Contributes(service_pages=(page,)))]) == [
        "shop.shops must say which kind of service it shows: app or database"
    ]


def test_the_pages_of_apps_keep_their_address():
    """/projects/{project}/apps/{app}/{tab}"""
    for place, extra in (("project_tabs", {}), ("service_pages", {"kind": "app"})):
        meta = shop(contributes=Contributes(**{place: (Item("shop.apps", "Apps", 1, **extra),)}))
        assert problems([meta]) == ["shop.apps is at the address of the apps' own pages"]


def _of_an_app(place: str) -> list[tuple[str, bool]]:
    items = [i for p in registry.plugins() for i in getattr(p.meta.contributes, place)]
    return [(i.id, i.for_git_apps) for i in sorted(items, key=lambda i: i.order)]


def test_what_the_page_of_an_app_has():
    assert _of_an_app("app_tabs") == [
        ("core.overview", False), ("core.deployments", False), ("core.logs", False), ("domains.domains", False),
        ("core.variables", False), ("core.settings", False),
    ]
    assert _of_an_app("app_settings") == [
        ("core.git", True), ("core.build", True), ("core.health-check", True), ("core.volumes", False),
        ("backups.backups", False), ("core.remove", False), ("previews.wordpress", False),
    ]
    assert _of_an_app("app_cards") == [("errors.errors", False)]


def test_what_can_be_added_to_a_project():
    items = [i for p in registry.plugins() for i in p.meta.contributes.new_items]
    # Domains, mailboxes, storage and AI access aren't services with a page of their own.
    assert {i.id: i.in_project for i in items if i.in_project} == {
        "core.project": "App from Git", "templates.template": "App from the marketplace", "databases.database": "Database",
    }


def test_databases_have_a_page():
    databases = next(p.meta for p in registry.plugins() if p.meta.key == "databases")
    assert [(i.id, i.kind) for i in databases.contributes.service_pages] == [("databases.databases", "database")]


def test_two_plugins_cannot_share_a_key():
    assert problems([shop(), shop()]) == ["two plugins are called shop"]


def test_plugins_cannot_need_each_other_in_a_circle():
    metas = [PluginMeta("a", "A", "", requires=("b",)), PluginMeta("b", "B", "", requires=("a",))]
    assert problems(metas) == ["a and b need each other"]


def test_switchable_plugins():
    assert {m.key for m in registry.switchable()} == {
        "backups", "databases", "analytics", "errors", "uptime", "cron", "templates",
        "storage", "security", "crowdsec", "ai", "addons", "usage", "importers", "mcp", "previews",
    }


def test_domains_dns_and_mail_are_part_of_the_system():
    for key in ("domains", "mail"):
        meta = registry.get(key)
        assert meta is not None and meta.core


def test_the_old_menu_is_unchanged():
    assert [(m.nav_label, m.nav_href) for m in registry.nav_items()] == [
        ("Home", "/"), ("Login", "/auth/login"), ("Dashboard", "/dashboard"), ("Mail", "/mail"),
        ("DNS", "/dns"), ("Admin", "/admin"),
    ]


def test_the_console_reads_these_manifests():
    """The console's sample data and its "every item has a screen" test use this file.

    After an intended change: UPDATE_SNAPSHOTS=1 pytest tests/test_plugin_manifests.py
    """
    manifests = []
    shown = [p.meta for p in registry.plugins() if not p.meta.core or p.meta.contributes != Contributes()]
    for meta in sorted(shown, key=lambda meta: not meta.core):
        fields = asdict(meta)
        del fields["nav_label"], fields["nav_href"]
        manifests.append(fields)
    current = json.loads(json.dumps(manifests))  # tuples become lists, as in the file
    if os.environ.get("UPDATE_SNAPSHOTS"):
        CONSOLE_COPY.write_text(json.dumps(current, indent=2) + "\n")
    assert json.loads(CONSOLE_COPY.read_text()) == current
