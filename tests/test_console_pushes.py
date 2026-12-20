"""`/api/v1/console/projects/{slug}/settings/git/pushes`: deploy each push to the app's branch."""

from app.config import get_settings
from tests.deploy_fakes import host  # noqa: F401
from tests.test_console_projects import shop  # noqa: F401

PATH = "/settings/git/pushes"


def test_pushes_are_off_until_turned_on(shop):  # noqa: F811
    git = shop.call("GET", "/settings/git").json()
    assert (git["pushes"], git["pushUrl"]) == ("no", "")


def test_turning_them_on_shows_the_secret_once(client, shop):  # noqa: F811
    made = shop.call("POST", PATH, {"previews": True})
    assert made.status_code == 201, made.text
    hook = made.json()
    assert hook["url"].startswith(get_settings().base_url + "/api/v1/webhooks/github/")
    assert len(hook["secret"]) == 40 and hook["pushes"] == "previews"
    git = shop.call("GET", "/settings/git").json()
    assert (git["pushes"], git["pushUrl"]) == ("previews", hook["url"])
    assert "secret" not in git
    listed = client.get("/api/v1/deploy-hooks", headers=shop.people.owner).json()
    assert [(h["project"], h["ref"], h["previews"]) for h in listed] == [("shop", "main", True)]


def test_turning_them_on_again_gives_a_new_secret(client, shop):  # noqa: F811
    first = shop.call("POST", PATH, {"previews": False}).json()
    second = shop.call("POST", PATH, {"previews": False}).json()
    assert first["secret"] != second["secret"] and first["url"] != second["url"]
    assert second["pushes"] == "yes"
    assert len(client.get("/api/v1/deploy-hooks", headers=shop.people.owner).json()) == 1


def test_turning_them_off(client, shop):  # noqa: F811
    shop.call("POST", PATH, {"previews": True})
    off = shop.call("DELETE", PATH)
    assert off.status_code == 200, off.text
    assert (off.json()["pushes"], off.json()["pushUrl"]) == ("no", "")
    assert client.get("/api/v1/deploy-hooks", headers=shop.people.owner).json() == []


def test_members_and_other_teams_cannot(shop):  # noqa: F811
    assert shop.call("POST", PATH, {"previews": True}, who=shop.people.member).status_code == 403
    assert shop.call("DELETE", PATH, who=shop.people.member).status_code == 403
    assert shop.call("POST", PATH, {"previews": True}, who=shop.people.other).status_code == 404


def test_the_branch_a_hook_set_stays(client, shop):  # noqa: F811
    from tests.deploy_fakes import GIT

    hook = {"project": "shop", "git_url": GIT, "ref": "live"}
    assert client.post("/api/v1/deploy-hooks", headers=shop.people.owner, json=hook).status_code == 200
    assert shop.call("GET", "/settings/git").json()["branch"] == "live"
    shop.call("POST", PATH, {"previews": False})
    assert shop.call("GET", "/settings/git").json()["branch"] == "live"
    listed = client.get("/api/v1/deploy-hooks", headers=shop.people.owner).json()
    assert [h["ref"] for h in listed] == ["live"]
    shop.call("DELETE", PATH)
    assert shop.call("GET", "/settings/git").json()["branch"] == "live"
