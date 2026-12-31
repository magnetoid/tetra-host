"""What the marketplace shows: which templates are one app, and what each is called."""

import asyncio
from types import SimpleNamespace

import pytest

from app.modules.apps.service import AppsService
from app.services import shelf as shelves
from app.services.app_catalog import load_catalog, refused_templates
from app.services.docker_engine import DockerEngineError
from app.services.shelf import CATEGORIES, find, not_yet, put_together, shelf

# Their makers write them small.
SMALL_NAMES = {"code-server", "imgcompress", "linkding", "listmonk", "marimo", "n8n", "ntfy", "soketi"}


def _template(slug: str) -> SimpleNamespace:
    return SimpleNamespace(slug=slug, description="What it does.", tags=[], logo="")


def test_every_offered_template_is_on_the_shelf_once():
    slugs = [kind.slug for app in shelf() for kind in app.kinds] + list(not_yet()) + list(refused_templates())
    assert sorted(slugs) == sorted(t.slug for t in load_catalog())


def test_wordpress_is_one_app():
    app = find("wordpress")
    assert app.name == "WordPress" and app.popular
    assert [k.label for k in app.kinds] == ["With MariaDB", "With MySQL", "With a database of your own"]
    assert [k.recommended for k in app.kinds] == [True, False, False]
    assert find("wordpress-with-mysql") is None


def test_when_the_recommended_kind_cannot_be_offered_the_next_is():
    written = {
        "blog": {"name": "Blog", "category": "Websites", "kinds": {"blog-a": "A", "blog-b": "B"}},
        "gone": {"name": "Gone", "category": "Websites", "kinds": {"gone-a": "A"}},
    }
    apps = put_together(written, [_template("blog-b")])
    assert [app.id for app in apps] == ["blog"]
    assert [(k.slug, k.recommended) for k in apps[0].kinds] == [("blog-b", True)]


def test_a_template_that_nobody_put_on_the_shelf_does_not_stop_the_panel():
    assert put_together({}, [_template("new")]) == ()


def test_categories_are_ours():
    assert len(CATEGORIES) == 14
    assert {app.category for app in shelf()} == set(CATEGORIES)


def test_names_are_written_as_their_makers_do():
    assert {app.name for app in shelf() if app.name == app.name.lower()} == SMALL_NAMES
    assert len({app.name for app in shelf()}) == len(shelf())
    assert [app.name for app in shelf()] == sorted((app.name for app in shelf()), key=str.lower)


def test_every_app_says_what_it_does_in_letters_that_can_be_seen():
    for app in shelf():
        assert len(app.description) > 15 and "\u2060" not in app.description, app.id


# Opening one of the server's ports is a decision: two apps can't have the same one.
OPENS_PORTS = {
    "emqx-enterprise", "forgejo", "gitea", "gitlab", "jitsi", "minecraft", "mosquitto", "rabbitmq", "sftpgo",
    "syncthing", "terraria-server",
}  # fmt: skip


def test_ports_of_the_server_are_known():
    templates = {t.slug: t.decoded_compose() for t in load_catalog()}
    assert {app.id for app in shelf() if any("\n    ports:" in templates[k.slug] for k in app.kinds)} == OPENS_PORTS


@pytest.fixture
def service():
    found = AppsService(SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())))
    found.actions_enabled = True
    return found


def test_what_cannot_be_offered_yet_is_refused_with_its_reason(service, monkeypatch):
    async def nowhere(*args):
        return None

    monkeypatch.setattr("app.modules.apps.service.placement_environment", nowhere)
    listed = {t.slug for t in asyncio.run(service.list_catalog())}
    assert "ghost" in listed and not listed & not_yet().keys()
    with pytest.raises(DockerEngineError) as refused:
        asyncio.run(service.install_for_tenant(None, "team", slug="bugsink"))
    assert refused.value.code == 422
    assert refused.value.message == (
        "This app can't be installed yet. It asks for settings that the panel can't take yet."
    )
    assert "unleash-without-database" in shelves.not_yet()
    assert shelves.not_yet()["stalwart"] == "It needs the ports of the server's own mail."
