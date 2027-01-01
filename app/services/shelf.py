"""The marketplace's shelf: templates that belong together are one app, under a name and a category of ours.

``app/catalog/shelf.json`` holds what we decide: names, categories, kinds, what is popular, and what can't be offered
yet. ``templates.json`` beside it holds what comes from the source.
"""

import json
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from app.services.app_catalog import AppTemplate, load_catalog, refused_templates

SHELF_PATH = Path(__file__).resolve().parents[1] / "catalog" / "shelf.json"
_WRITTEN = json.loads(SHELF_PATH.read_text(encoding="utf-8"))

CATEGORIES: tuple[str, ...] = tuple(_WRITTEN["categories"])


class Kind(BaseModel):
    """One template of an app, such as "With MariaDB". ``label`` is empty when it is the only one."""

    slug: str
    label: str = ""
    recommended: bool = False


class ShelfApp(BaseModel):
    id: str
    name: str
    description: str
    category: str
    tags: list[str] = []
    logo: str = ""
    popular: bool = False
    # Its project on GitHub, as owner/name. Empty when it has none there.
    repo: str = ""
    kinds: list[Kind]


def put_together(written: dict[str, dict], templates: Iterable[AppTemplate]) -> tuple[ShelfApp, ...]:
    """The apps that have at least one template among ``templates``. The first kind that is there is recommended."""
    there = {template.slug: template for template in templates}
    apps = []
    for app_id, app in written.items():
        labels = app.get("kinds") or {app_id: ""}
        kinds = [slug for slug in labels if slug in there]
        if not kinds:
            continue
        first = there[kinds[0]]
        apps.append(
            ShelfApp(
                id=app_id, name=app["name"], category=app["category"], popular=app.get("popular", False),
                repo=app.get("repo", ""),
                description=app.get("description") or first.description,
                tags=first.tags, logo=next((there[slug].logo for slug in kinds if there[slug].logo), ""),
                kinds=[
                    Kind(slug=slug, label=labels[slug] if len(kinds) > 1 else "", recommended=slug == kinds[0])
                    for slug in kinds
                ],
            )
        )
    return tuple(sorted(apps, key=lambda app: app.name.lower()))


def not_yet() -> dict[str, str]:
    """Templates that pass the safety check and still can't start here, each with its reason."""
    return _WRITTEN["not_yet"]


@lru_cache(maxsize=1)
def shelf() -> tuple[ShelfApp, ...]:
    out = {*refused_templates(), *not_yet()}
    return put_together(_WRITTEN["apps"], [t for t in load_catalog() if t.slug not in out])


def find(app_id: str) -> ShelfApp | None:
    return next((app for app in shelf() if app.id == app_id), None)
