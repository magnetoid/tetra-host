"""`/api/v1/console/projects/{slug}/environments`: add a staging environment, delete one or a preview."""

import asyncio

from tests.deploy_fakes import host  # noqa: F401
from tests.test_console_projects import shop  # noqa: F401


def _slugs(shop) -> list[str]:  # noqa: F811
    return [e["slug"] for e in shop.call("GET").json()["environments"]]


def test_add_and_delete_an_environment(shop):  # noqa: F811
    made = shop.call("POST", "/environments", {"name": " QA team "})
    assert made.status_code == 201, made.text
    env = made.json()
    assert (env["slug"], env["name"], env["kind"]) == ("qa-team", "QA team", "staging") and env["id"]
    assert _slugs(shop) == ["production", "qa-team"]
    again = shop.call("POST", "/environments", {"name": "QA team"})
    assert (again.status_code, again.json()["detail"]) == (409, "An environment named 'qa-team' already exists.")
    assert shop.call("DELETE", "/environments/qa-team").status_code == 204
    assert _slugs(shop) == ["production"]


def test_an_environment_with_apps_stays(client, shop):  # noqa: F811
    shop.call("POST", "/environments", {"name": "Staging"})
    added = shop.call("POST", "/apps", {"name": "api", "repository": "github.com/acme/api"}, env="staging")
    assert added.status_code == 201, added.text
    kept = shop.call("DELETE", "/environments/staging")
    assert (kept.status_code, kept.json()["detail"]) == (409, "Move the environment's apps before deleting it.")


def test_production_stays(shop):  # noqa: F811
    kept = shop.call("DELETE", "/environments/production")
    assert (kept.status_code, kept.json()["detail"]) == (409, "Production stays. Delete the project instead.")


def test_a_preview_goes_with_its_app(shop):  # noqa: F811
    from app.modules.deploys.service import DeploysService
    from tests.deploy_fakes import GIT, settled
    from tests.plugin_people import team_id

    async def preview():
        await DeploysService(None).deploy_preview_for_tenant(
            await team_id("acme"), git_url=GIT, branch="new", project="shop", port=3000
        )
        await settled()

    asyncio.run(preview())
    slug = next(s for s in _slugs(shop) if s.startswith("preview"))
    assert shop.call("DELETE", f"/environments/{slug}").status_code == 204
    assert _slugs(shop) == ["production"]
    assert ("down", "shop-git-new") in shop.host.did and "shop-git-new" not in shop.host.images


def test_members_and_other_teams_cannot(shop):  # noqa: F811
    assert shop.call("POST", "/environments", {"name": "QA"}, who=shop.people.member).status_code == 403
    assert shop.call("POST", "/environments", {"name": "QA"}, who=shop.people.other).status_code == 404
    shop.call("POST", "/environments", {"name": "QA"})
    assert shop.call("DELETE", "/environments/qa", who=shop.people.member).status_code == 403
    assert shop.call("DELETE", "/environments/qa", who=shop.people.other).status_code == 404


def test_a_preview_stays_while_actions_are_off(shop, monkeypatch):  # noqa: F811
    from app.config import get_settings
    from app.modules.deploys.service import DeploysService
    from tests.deploy_fakes import GIT, settled
    from tests.plugin_people import team_id

    async def preview():
        await DeploysService(None).deploy_preview_for_tenant(
            await team_id("acme"), git_url=GIT, branch="new", project="shop", port=3000
        )
        await settled()

    asyncio.run(preview())
    slug = next(s for s in _slugs(shop) if s.startswith("preview"))
    monkeypatch.setattr(get_settings(), "enable_provider_actions", False)
    kept = shop.call("DELETE", f"/environments/{slug}")
    assert kept.status_code == 403, kept.text
    assert slug in _slugs(shop) and "shop-git-new" in shop.host.images


def test_nothing_waits_for_docker_while_an_app_is_moved(shop, monkeypatch):  # noqa: F811
    """Whoever moves an app holds the turn of every deployment until it is saved."""
    from app.modules.console.service import ConsoleService

    shown = ConsoleService._view_services
    open_while_asking = []

    async def ask(self, services):
        open_while_asking.append(self.session.in_transaction())
        return await shown(self, services)

    staging = shop.call("POST", "/environments", {"name": "Staging"}).json()["id"]
    service = shop.call("GET").json()["services"][0]["id"]
    monkeypatch.setattr(ConsoleService, "_view_services", ask)
    moved = shop.call("POST", f"/services/{service}/move", {"environment": staging})
    assert moved.status_code == 200, moved.text
    assert open_while_asking == [False]
