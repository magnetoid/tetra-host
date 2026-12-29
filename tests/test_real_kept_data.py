"""The data of a removed app, with a real Docker: GitHub's machines run this (`real-docker` in
ci.yml)."""

import asyncio
import base64
import os
import subprocess

import pytest
import yaml

from app.config import get_settings
from app.modules.importers.compose import MADE_BY
from app.modules.importers.host import HostOps
from app.services.app_catalog import AppTemplate
from app.services.docker_engine import DockerEngine, DockerEngineError
from tests.plugin_people import seed_people

pytestmark = pytest.mark.skipif(
    os.environ.get("TETRA_REAL_DOCKER") != "1", reason="needs a Docker that it may fill with tests"
)

APP = "wiki-real-kept"
VOLUME = f"{APP}_data"
COMPOSE = """
services:
  web:
    image: busybox:1.36
    command: ["sleep", "infinity"]
    volumes: ["data:/data"]
volumes: {data: {}}
"""


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout.strip()


def in_app(script: str) -> str:
    [container] = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={APP}").split()
    return docker("exec", container, "sh", "-c", script)


def is_there() -> bool:
    return VOLUME in docker("volume", "ls", "-q").split()


@pytest.fixture
def people(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    async def get_template(self, slug):
        return AppTemplate(slug=slug, name="Wiki", compose_b64=base64.b64encode(COMPOSE.encode()).decode())

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)
    yield seed_people(client)
    subprocess.run(["docker", "compose", "-p", APP, "down", "--volumes"], check=False)
    subprocess.run(["docker", "volume", "rm", "--force", VOLUME], check=False)


@pytest.mark.parametrize("imported", [False, True])
def test_nobody_gets_the_data_of_a_removed_app(client, people, imported):
    def install(who):
        return client.post("/api/v1/apps/install", headers=who, json={"slug": "wiki", "name": APP})

    assert install(people.owner).status_code == 200
    if imported:
        # As the importer does it: the volume was made by hand, so Compose doesn't call it its own.
        docker("compose", "-p", APP, "down", "--volumes")
        docker("volume", "create", VOLUME)
        subprocess.run(
            ["docker", "compose", "-p", APP, "-f", "-", "up", "-d"], input=COMPOSE, text=True, check=True
        )
        assert docker("volume", "inspect", "--format", '{{index .Labels "com.docker.compose.project"}}', VOLUME) == ""
    in_app("echo ours > /data/secret")

    assert client.delete(f"/api/v1/apps/{APP}", headers=people.owner).status_code == 200
    assert is_there()
    refused = install(people.other)
    assert (refused.status_code, refused.json()["detail"]) == (409, f"The name '{APP}' is taken. Choose another name.")
    assert install(people.owner).status_code == 409

    place = f"/api/v1/console/projects/{APP}"
    [kept] = client.get(place, headers=people.owner).json()["keptData"]
    gone = client.delete(f"{place}/kept-data/{kept['id']}", headers=people.owner, params={"confirm": APP})
    assert gone.status_code == 204, gone.text
    assert not is_there()

    assert install(people.other).status_code == 200
    assert in_app("ls /data") == ""
    # Together with its data in one step.
    assert client.delete(f"/api/v1/apps/{APP}", headers=people.other, params={"volumes": True}).status_code == 200
    assert not is_there()


def test_a_stack_nobody_has_on_record_is_left_alone(client, people):
    """Started by hand on the server. An app of its name would replace its container and get its files."""
    def up():
        subprocess.run(["docker", "compose", "-p", APP, "-f", "-", "up", "-d"], input=COMPOSE, text=True, check=True)

    def looks() -> str:
        return docker("inspect", "--format", "{{.Id}} {{.State.StartedAt}} {{.State.Running}}", container)

    def refused() -> None:
        for path, body in (
            ("/deploys/git", {"git_url": "https://github.com/acme/shop", "ref": "main", "name": APP, "port": 8000}),
            ("/apps/install", {"slug": "wiki", "name": APP}),
        ):
            said = client.post(f"/api/v1{path}", headers=people.owner, json=body)
            assert (said.status_code, said.json()["detail"]) == (409, f"The name '{APP}' is taken. Choose another name.")

    up()
    [container] = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={APP}").split()
    in_app("echo ours > /data/secret")
    before = looks()
    refused()
    assert looks() == before and in_app("cat /data/secret") == "ours"
    # Stopped, and with only its files left, it is still somebody's.
    docker("stop", "--time", "1", container)
    refused()
    subprocess.run(["docker", "compose", "-p", APP, "down"], check=True)
    refused()
    up()
    assert in_app("cat /data/secret") == "ours"


def test_an_import_knows_what_it_made(client, people):
    """Its own check of a name, and its copy, against a stack and volumes that Docker made."""
    source, host = f"{APP}_source", HostOps(DockerEngine(), helper_image=get_settings().import_helper_image)
    marked = yaml.safe_load(COMPOSE)
    marked["services"]["web"]["labels"] = {MADE_BY: "run-1"}
    marked["volumes"]["data"] = {"name": VOLUME}

    def copy(run: str, *earlier: str) -> None:
        asyncio.run(host.copy_volume(source, VOLUME, run_id=run, earlier=earlier))

    try:
        docker("volume", "create", source)
        docker("run", "--rm", "--volume", f"{source}:/v", "busybox:1.36", "sh", "-c", "echo ours > /v/secret")
        docker("volume", "create", VOLUME)
        with pytest.raises(DockerEngineError, match="isn't this import's"):
            copy("run-1")
        assert docker("run", "--rm", "--volume", f"{VOLUME}:/v", "busybox:1.36", "ls", "/v") == ""

        docker("volume", "rm", VOLUME)
        copy("run-1")
        subprocess.run(
            ["docker", "compose", "-p", APP, "-f", "-", "up", "-d"], input=yaml.safe_dump(marked), text=True, check=True
        )
        assert in_app("cat /data/secret") == "ours"
        assert asyncio.run(host.stacks_there())[APP] == {"run-1"}
        assert asyncio.run(host.volumes_there())[VOLUME] == ("", "run-1")

        docker("compose", "-p", APP, "down")
        with pytest.raises(DockerEngineError, match="isn't this import's"):
            copy("run-2")
        copy("run-2", "run-1")
        assert asyncio.run(host.volumes_there())[VOLUME] == ("", "run-2")
    finally:
        subprocess.run(["docker", "compose", "-p", APP, "down"], check=False)
        subprocess.run(["docker", "volume", "rm", "--force", source], check=False)


def test_two_names_that_docker_joins_the_same_way(client, people, monkeypatch):
    """"a" with the volume "b_data" and "a_b" with "data" are both "a_b_data"."""
    texts = {"long": COMPOSE.replace("data", "b_data").replace("/b_data", "/data"), "short": COMPOSE}

    async def get_template(self, slug):
        return AppTemplate(slug=slug, name="Wiki", compose_b64=base64.b64encode(texts[slug].encode()).decode())

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)

    def install(who, slug, name):
        return client.post("/api/v1/apps/install", headers=who, json={"slug": slug, "name": name})

    try:
        assert install(people.owner, "long", APP).status_code == 200
        assert f"{APP}_b_data" in docker("volume", "ls", "-q").split()
        assert install(people.other, "short", f"{APP}_b").status_code == 409
        in_app("echo ours > /data/secret")
        # Why the panel has to say no: Compose gives the volume away.
        subprocess.run(
            ["docker", "compose", "-p", f"{APP}_b", "-f", "-", "up", "-d"], input=COMPOSE, text=True, check=True
        )
        [other] = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={APP}_b").split()
        assert docker("exec", other, "cat", "/data/secret") == "ours"
    finally:
        subprocess.run(["docker", "compose", "-p", f"{APP}_b", "down"], check=False)
        subprocess.run(["docker", "compose", "-p", APP, "down"], check=False)
        subprocess.run(["docker", "volume", "rm", "--force", f"{APP}_b_data"], check=False)


def test_an_app_that_doesnt_start_leaves_no_data(client, people, monkeypatch):
    broken = COMPOSE.replace("  web:", "  no:\n    image: busybox:no-such-version\n    volumes: [\"data:/data\"]\n  web:")
    good = COMPOSE

    async def get_template(self, slug):
        text = broken if slug == "broken" else good
        return AppTemplate(slug=slug, name="Wiki", compose_b64=base64.b64encode(text.encode()).decode())

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)

    def install(slug):
        return client.post("/api/v1/apps/install", headers=people.owner, json={"slug": slug, "name": APP})

    assert install("broken").status_code == 502
    assert not is_there()
    assert install("good").status_code == 200
