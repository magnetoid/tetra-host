"""`/api/v1/console/projects/{slug}/volumes`: where an app keeps data that outlives a restart."""

from tests.deploy_fakes import host  # noqa: F401
from tests.test_console_projects import shop  # noqa: F401


def _mounts(monkeypatch, asked: list[str]):
    async def mounts(self, project):
        asked.append(project)
        return [
            {"service": "app", "type": "volume", "name": f"{project}_uploads", "destination": "/srv/uploads", "read_only": False},
            {"service": "app", "type": "bind", "name": "", "destination": "/etc/app.conf", "read_only": True},
        ]

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.stack_mounts", mounts)


def test_lists_the_apps_volumes(shop, monkeypatch):  # noqa: F811
    asked: list[str] = []
    _mounts(monkeypatch, asked)
    seen = shop.call("GET", "/volumes")
    assert seen.status_code == 200, seen.text
    assert seen.json() == {
        "app": "shop",
        "note": "",
        "mounts": [
            {"service": "app", "type": "volume", "name": "shop_uploads", "destination": "/srv/uploads", "readOnly": False},
            {"service": "app", "type": "bind", "name": "", "destination": "/etc/app.conf", "readOnly": True},
        ],
    }
    assert asked == ["shop"]
    assert shop.call("GET", "/volumes", who=shop.people.member).status_code == 200


def test_an_environment_without_apps_says_so(shop, monkeypatch):  # noqa: F811
    _mounts(monkeypatch, [])
    shop.call("POST", "/environments", {"name": "Staging"})
    seen = shop.call("GET", "/volumes", env="staging").json()
    assert seen == {"app": None, "note": "Add an app first.", "mounts": []}


def test_other_teams_cannot_look(shop, monkeypatch):  # noqa: F811
    asked: list[str] = []
    _mounts(monkeypatch, asked)
    assert shop.call("GET", "/volumes", who=shop.people.other).status_code == 404
    assert asked == []


def test_docker_trouble_is_explained(shop, monkeypatch):  # noqa: F811
    from app.services.docker_engine import DockerEngineError

    async def broken(self, project):
        raise DockerEngineError(message="docker not available", code=503)

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.stack_mounts", broken)
    seen = shop.call("GET", "/volumes")
    assert (seen.status_code, seen.json()["detail"]) == (502, "The app's volumes couldn't be read just now.")
