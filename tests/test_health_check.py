"""A new version goes live only after it answers."""

import asyncio

import httpx
import pytest

from app.services.docker_engine import ContainerState, DockerEngine, DockerEngineError
from app.services.health import HealthCheck, HealthCheckFailed, HealthCheckStopped, ask

COMPOSE = "services:\n  app:\n    image: img:1\n    restart: unless-stopped\n"


class Engine:
    """Remembers what was started and removed. ``states`` is what each look at it finds."""

    def __init__(self, *states: ContainerState) -> None:
        self.states = list(states) or [ContainerState("running", "10.0.0.5")]
        self.did: list[tuple[str, str]] = []
        self.compose = ""

    async def deploy_stack(self, project, compose, env=None, **_):
        self.did.append(("up", project))
        self.compose = compose

    async def container_state(self, project):
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    async def logs(self, project, *, tail=200):
        return "app-1  | Error: no database"

    async def remove_stack(self, project, *, volumes=False):
        self.did.append(("down", project))


def check(engine, *answers, path="/health", seconds=3):
    """Runs one check on a clock that moves a second per look. Returns the lines it wrote."""
    said: list[str] = []
    asked: list[tuple] = []
    now = {"t": 0.0}
    queue = list(answers)

    async def probe(address, port, path, host):
        asked.append((address, port, path, host))
        return queue.pop(0) if len(queue) > 1 else queue[0]

    async def sleep(seconds):
        now["t"] += seconds

    async def say(line):
        said.append(line)

    async def go():
        await HealthCheck(engine, probe=probe, sleep=sleep, clock=lambda: now["t"]).run(
            "blog_next", COMPOSE, port=3000, path=path, seconds=seconds, host="blog.example", say=say
        )

    return go, said, asked


def test_passes_once_it_answers():
    engine = Engine()
    go, said, asked = check(engine, "nobody answered", None)
    asyncio.run(go())
    assert asked == [("10.0.0.5", 3000, "/health", "blog.example")] * 2
    assert engine.did == [("up", "blog_next"), ("down", "blog_next")]
    # It must not come back by itself, or a crash would look like a slow start.
    assert "restart: 'no'" in engine.compose
    assert said[-1] == "✓ /health answered"


@pytest.mark.parametrize("answer", [None, "it answered 500"])
def test_the_copy_leaves_no_volumes_behind(answer):
    """An image can declare volumes. Each copy gets its own, which nothing uses again."""
    commands: list[list[str]] = []

    async def runner(argv, stdin, env):
        commands.append(argv)
        return 0, "", ""

    class Real(Engine):
        remove_stack = DockerEngine(runner=runner).remove_stack

    go, *_ = check(Real(), answer)
    if answer is None:
        asyncio.run(go())
    else:
        with pytest.raises(HealthCheckFailed):
            asyncio.run(go())
    downs = [c[-5:] for c in commands if "down" in c]
    assert downs == [["-p", "blog_next", "down", "--remove-orphans", "--volumes"]]


def test_gives_up_after_the_time_limit():
    engine = Engine()
    go, _, asked = check(engine, "it answered 500")
    with pytest.raises(HealthCheckFailed) as failed:
        asyncio.run(go())
    assert str(failed.value) == "The new version didn't pass its health check within 3 seconds: it answered 500."
    assert 3 <= len(asked) <= 5
    assert engine.did[-1] == ("down", "blog_next")


def test_stops_at_once_when_the_app_stops():
    engine = Engine(ContainerState("created", ""), ContainerState("exited", ""))
    go, said, asked = check(engine, None)
    with pytest.raises(HealthCheckFailed) as failed:
        asyncio.run(go())
    assert str(failed.value) == "The new version stopped right after it started."
    assert asked == []
    assert "app-1  | Error: no database" in said
    assert engine.did[-1] == ("down", "blog_next")


def test_the_copy_is_removed_when_it_cannot_start_or_the_work_is_stopped():
    class Broken(Engine):
        async def deploy_stack(self, project, compose, env=None, **_):
            raise DockerEngineError(message="no space left", code=502)

    engine = Broken()
    go, *_ = check(engine, None)
    with pytest.raises(DockerEngineError, match="no space left"):
        asyncio.run(go())
    assert engine.did == [("down", "blog_next")]

    class Stopped(Engine):
        async def container_state(self, project):
            raise asyncio.CancelledError

    engine = Stopped()
    go, *_ = check(engine, None)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(go())
    assert engine.did[-1] == ("down", "blog_next")


def test_what_counts_as_an_answer():
    def answering(status):
        return httpx.MockTransport(lambda request: httpx.Response(status, text=request.headers["host"]))

    async def result(status):
        return await ask("10.0.0.5", 3000, "/health", "blog.example", transport=answering(status))

    assert asyncio.run(result(200)) is None
    assert asyncio.run(result(302)) is None  # a redirect, such as to https
    assert asyncio.run(result(404)) == "/health answered 404"
    assert asyncio.run(result(503)) == "/health answered 503"


def test_without_a_page_an_open_port_is_enough():
    async def go():
        async def serve(reader, writer):
            writer.close()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        assert await ask("127.0.0.1", port, "", "") is None
        server.close()
        await server.wait_closed()
        assert await ask("127.0.0.1", port, "", "") == f"nothing answered on port {port}"

    asyncio.run(go())


def test_the_engine_reads_the_state_and_address():
    async def runner(argv, stdin, env):
        if "ps" in argv:
            return 0, '{"ID": "c1"}', ""
        assert argv[1:] == ["inspect", "c1"]
        return 0, (
            '[{"State": {"Status": "running"}, "NetworkSettings": {"Networks": '
            '{"a": {"IPAddress": ""}, "b": {"IPAddress": "172.18.0.4"}}}}]'
        ), ""

    async def nothing(argv, stdin, env):
        return 0, "", ""

    assert asyncio.run(DockerEngine(runner=runner).container_state("x")) == ContainerState("running", "172.18.0.4")
    assert asyncio.run(DockerEngine(runner=nothing).container_state("x")) == ContainerState("missing", "")


def test_a_stack_that_is_up_is_only_asked():
    engine, said = Engine(), []

    async def probe(*_):
        return None

    async def say(line):
        said.append(line)

    asyncio.run(HealthCheck(engine, probe=probe).answers(
        "blog", port=3000, path="", seconds=5, host="", say=say
    ))
    assert engine.did == [] and said == ["✓ port 3000 answered"]


def test_somebody_who_gave_up_doesnt_wait_for_a_slow_answer():
    async def probe(*_):
        await asyncio.sleep(600)

    async def say(line):
        pass

    async def go():
        await asyncio.wait_for(HealthCheck(Engine(), probe=probe).answers(
            "blog", port=3000, path="", seconds=900, host="", say=say, given_up=lambda: True
        ), 5)

    with pytest.raises(HealthCheckStopped):
        asyncio.run(go())
