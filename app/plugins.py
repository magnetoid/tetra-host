"""Plugins: what each one declares, and the registry of those that are loaded.

A manifest says what a plugin adds to the panel. The panel is built from these and nothing
else, so the core knows no feature by name. Whether a plugin is on is decided in
``app/services/plugin_state.py``.
"""

from collections.abc import Sequence
from dataclasses import dataclass, fields
from typing import Literal, Protocol

from fastapi import APIRouter, FastAPI

from app.models.admin import ROLE_OWNER, ROLE_PLATFORM_ADMIN
from app.models.team import ROLE_ADMIN, ROLE_MEMBER

ROLES = frozenset({ROLE_PLATFORM_ADMIN, ROLE_OWNER, ROLE_ADMIN, ROLE_MEMBER})

# Anything else would crowd the main menu until it is as confusing as the one it replaces.
MENU_ALLOWED = frozenset({"analytics", "core", "domains", "templates", "usage"})


@dataclass(frozen=True)
class Item:
    """Something a plugin adds to the panel."""

    # "{plugin key}.{segment}". The segment is the last part of the item's address.
    id: str
    label: str
    order: int
    description: str = ""
    # Who may see it. Everyone when empty.
    roles: tuple[str, ...] = ()
    # A tab or a settings section that only makes sense for an app deployed from Git.
    for_git_apps: bool = False
    # On a service's page: the kind of service it shows, "app" or "database".
    kind: str = ""
    # On something new: what it is called inside a project, such as "App from Git". Without it,
    # it isn't a service, so a project doesn't offer it.
    in_project: str = ""
    # Also for a member who was given only some projects: in those that they "look" at, in those whose
    # "mail" they look after, or "any" way. Its endpoints need rules in app/services/reach.py.
    for_limited: Literal["", "any", "look", "mail"] = ""

    @property
    def segment(self) -> str:
        return self.id.partition(".")[2]


@dataclass(frozen=True)
class Contributes:
    """The fixed places a plugin may add to."""

    menu: tuple[Item, ...] = ()
    project_tabs: tuple[Item, ...] = ()
    # What a project has besides apps and databases, each a group in the list of services on Overview.
    overview_services: tuple[Item, ...] = ()
    overview_cards: tuple[Item, ...] = ()
    project_settings: tuple[Item, ...] = ()
    # The page of one app, at /projects/{project}/apps/{app}: its tabs, the sections of its
    # settings, and the cards on its overview.
    app_tabs: tuple[Item, ...] = ()
    app_settings: tuple[Item, ...] = ()
    app_cards: tuple[Item, ...] = ()
    # What services use: on a project's Overview about all of them, on an app's about that one, and
    # in every environment except previews. The other cards are only for production.
    use_cards: tuple[Item, ...] = ()
    # Numbers on Projects: one column of the list, and up to two totals above it.
    project_numbers: tuple[Item, ...] = ()
    # The tabs of one domain's page.
    domain_tabs: tuple[Item, ...] = ()
    team_settings: tuple[Item, ...] = ()
    admin_sections: tuple[Item, ...] = ()
    # The signed-in person's own page, at /account/{segment}.
    account_sections: tuple[Item, ...] = ()
    new_items: tuple[Item, ...] = ()
    # The page of one service, at /projects/{project}/{segment}/{service}.
    service_pages: tuple[Item, ...] = ()


@dataclass(frozen=True)
class Choice:
    value: str
    label: str


@dataclass(frozen=True)
class Setting:
    """Something a team may set for a plugin, on the plugin's own page in Settings.

    Values are text. What reads one asks ``app/services/plugin_settings.py``, which gives
    ``default`` until somebody sets it."""

    key: str
    label: str
    default: str
    kind: Literal["choice", "number", "time", "addresses"] = "choice"
    help: str = ""
    choices: tuple[Choice, ...] = ()
    # For a number.
    least: int = 0
    most: int = 0


PLACES: tuple[str, ...] = tuple(f.name for f in fields(Contributes))
SERVICE_KINDS = frozenset({"app", "database"})


@dataclass(frozen=True)
class PluginMeta:
    key: str
    label: str
    description: str
    version: str = "1.0.0"
    # Keys of plugins this one can't work without.
    requires: tuple[str, ...] = ()
    audience: Literal["team", "platform_admin"] = "team"
    # The core can't be switched off.
    core: bool = False
    # Off for everyone until a platform admin switches it on for the platform.
    starts_off: bool = False
    # What stops or goes on when it is switched off, shown before confirming.
    pauses: str = ""
    contributes: Contributes = Contributes()
    settings: tuple[Setting, ...] = ()
    # The old server-rendered panel only.
    nav_label: str = ""
    nav_href: str = ""


class TetraPlugin(Protocol):
    meta: PluginMeta

    def register(self, app: FastAPI) -> None:
        ...


class Plugin:
    """What most plugins are: a manifest, and the routers with their endpoints."""

    def __init__(self, meta: PluginMeta, *routers: APIRouter) -> None:
        self.meta = meta
        self.routers = routers

    def register(self, app: FastAPI) -> None:
        for router in self.routers:
            app.include_router(router)


def problems(metas: Sequence[PluginMeta]) -> list[str]:
    """Every broken manifest rule in plain words. Empty when all is well."""
    by_key = {meta.key: meta for meta in metas}
    found: list[str] = []
    keys = [meta.key for meta in metas]
    found += [f"two plugins are called {key}" for key in by_key if keys.count(key) > 1]
    segments: dict[str, list[str]] = {place: [] for place in PLACES}
    for meta in by_key.values():
        if meta.contributes.menu and meta.key not in MENU_ALLOWED:
            found.append(f"{meta.key} may not add to the menu")
        found += [
            f"{meta.key} needs {key}, which doesn't exist"
            for key in meta.requires
            if key not in by_key
        ]
        for place in PLACES:
            for item in getattr(meta.contributes, place):
                segments[place].append(item.segment)
                if not item.id.startswith(f"{meta.key}."):
                    found.append(f"{item.id} doesn't start with {meta.key}.")
                found += [
                    f"{item.id} names an unknown role: {role}"
                    for role in item.roles
                    if role not in ROLES
                ]
        named = [setting.key for setting in meta.settings]
        found += [f"{meta.key} has two settings called {key}" for key in dict.fromkeys(named) if named.count(key) > 1]
        found += [
            f"{meta.key}'s setting {setting.key} starts with something that can't be chosen"
            for setting in meta.settings
            if (setting.kind == "choice" and setting.default not in {c.value for c in setting.choices})
            or (setting.kind == "number" and not setting.least <= int(setting.default) <= setting.most)
        ]
        for item in (*meta.contributes.project_tabs, *meta.contributes.service_pages):
            if item.segment == "apps":
                found.append(f"{item.id} is at the address of the apps' own pages")
    tabs = set(segments["project_tabs"])
    for meta in by_key.values():
        for item in meta.contributes.service_pages:
            if item.segment in tabs:
                found.append(f"{item.id} is at the address of a project tab")
            if item.kind not in SERVICE_KINDS:
                found.append(f"{item.id} must say which kind of service it shows: app or database")
    for place, used in segments.items():
        found += [
            f"{place} has two items at {segment}"
            for segment in dict.fromkeys(used)
            if used.count(segment) > 1
        ]

    def needed(key: str) -> set[str]:
        seen: set[str] = set()
        waiting = list(by_key[key].requires)
        while waiting:
            current = waiting.pop()
            if current in by_key and current not in seen:
                seen.add(current)
                waiting += by_key[current].requires
        return seen

    circles = {
        frozenset(other for other in needed(key) if key in needed(other))
        for key in by_key
        if key in needed(key)
    }
    found += [f"{' and '.join(sorted(circle))} need each other" for circle in circles]
    return found


class PluginRegistry:
    def __init__(self) -> None:
        self._plugins: list[TetraPlugin] = []

    def add(self, plugin: TetraPlugin) -> None:
        self._plugins.append(plugin)

    def register_all(self, app: FastAPI) -> None:
        for plugin in self._plugins:
            plugin.register(app)

    def nav_items(self) -> list[PluginMeta]:
        return [p.meta for p in self._plugins if p.meta.nav_href]

    def plugins(self) -> list[TetraPlugin]:
        return list(self._plugins)

    def get(self, key: str) -> PluginMeta | None:
        return next((p.meta for p in self._plugins if p.meta.key == key), None)

    def switchable(self) -> list[PluginMeta]:
        return [p.meta for p in self._plugins if not p.meta.core]

    def clear(self) -> None:
        self._plugins.clear()


registry = PluginRegistry()
