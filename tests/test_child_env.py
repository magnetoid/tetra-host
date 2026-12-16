"""What the panel starts, such as git, nixpacks and docker, doesn't get the panel's secrets.

An app's build and an app's compose file can ask for any variable by its name."""

import asyncio

import pytest

from app.services import builder, docker_engine, registry


@pytest.fixture
def secrets(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret")
    monkeypatch.setenv("APP_SECRET", "app-secret")
    monkeypatch.setenv("SOMETHING_NEW", "new-secret")
    monkeypatch.setenv("DOCKER_HOST", "unix:///run/docker.sock")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example")


async def _streamed() -> str:
    lines: list[str] = []

    async def sink(line: str) -> None:
        lines.append(line)

    await builder._default_stream_runner(["env"], None, sink)
    return "\n".join(lines)


@pytest.mark.parametrize(
    "run",
    [
        lambda: builder._default_runner(["env"], None),
        _streamed,
        lambda: registry._default_runner(["env"], None),
        lambda: docker_engine._default_runner(["env"], None, None),
        lambda: docker_engine._default_runner(["env"], None, {"SERVICE_PASSWORD_DB": "for-the-app"}),
    ],
)
def test_children_start_without_secrets(secrets, run):
    seen = str(asyncio.run(run()))
    assert "secret" not in seen
    assert "PATH=" in seen and "HOME=" in seen
    assert "DOCKER_HOST=unix:///run/docker.sock" in seen
    assert "HTTPS_PROXY=http://proxy.example" in seen


def test_a_stack_gets_what_was_made_for_it(secrets):
    seen = str(asyncio.run(
        docker_engine._default_runner(["env"], None, {"SERVICE_PASSWORD_DB": "for-the-app"})
    ))
    assert "SERVICE_PASSWORD_DB=for-the-app" in seen


def test_compose_does_not_read_the_panels_env_file():
    """It looks for `.env` in the folder it is started in, which is the panel's own."""
    seen: list[list[str]] = []

    async def runner(argv, stdin, env):
        seen.append(argv)
        return 0, "", ""

    asyncio.run(docker_engine.DockerEngine(runner=runner).deploy_stack("blog", "services: {}"))
    (argv,) = seen
    assert argv[argv.index("--env-file") + 1] == "/dev/null"
    assert argv.index("--env-file") < argv.index("up")
