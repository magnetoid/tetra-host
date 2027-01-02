"""An installation from the marketplace without Docker: its images are there, and what was started runs."""

import pytest

from app.modules.apps import installing
from app.services.docker_engine import DockerEngine, Standing


def quick(monkeypatch) -> None:
    async def pull_images(self, project, compose, env, on_line): ...

    async def how_it_stands(self, project):
        return [Standing("c1", "web", "running", 0, 0)]

    monkeypatch.setattr(DockerEngine, "pull_images", pull_images)
    monkeypatch.setattr(DockerEngine, "how_it_stands", how_it_stands)
    monkeypatch.setattr(installing, "STEADY_SECONDS", 0)
    monkeypatch.setattr(installing, "LOOK_EVERY", 0)


@pytest.fixture(autouse=True)
def installs_are_quick(monkeypatch):
    quick(monkeypatch)
