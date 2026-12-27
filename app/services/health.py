"""The health check before a new version goes live.

The new version first runs as a copy beside the old one: its own stack, on the same private
network, but without a public address. It replaces the old version only after it answers. The
panel runs on the Docker host, so it reaches the copy at its address on the private network.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

import httpx
import yaml

from app.services.docker_engine import DockerEngine, DockerEngineError

logger = logging.getLogger(__name__)

DEFAULT_SECONDS = 60
_ONE_TRY = 5.0
_LOOK_UP = 0.5
_STOPPED = {"exited", "dead", "removing"}

# (address, port, path, host) -> None when it answered, else why not
Probe = Callable[[str, int, str, str], Awaitable[str | None]]


class HealthCheckFailed(DockerEngineError):
    """The new version didn't answer."""


class HealthCheckStopped(Exception):
    """Nobody waits for the answer any more."""


def _never() -> bool:
    return False


async def ask(
    address: str, port: int, path: str, host: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> str | None:
    """Ask once. Anything from 200 to 399 is an answer; without a page, an open port is."""
    if not path:
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(address, port), _ONE_TRY)
        except (OSError, TimeoutError):
            return f"nothing answered on port {port}"
        writer.close()
        return None
    try:
        async with httpx.AsyncClient(timeout=_ONE_TRY, transport=transport, trust_env=False) as client:
            # Many apps only answer to their own name.
            answer = await client.get(
                f"http://{address}:{port}{path}", headers={"Host": host} if host else None
            )
    except (httpx.HTTPError, httpx.InvalidURL):
        return f"{path} didn't answer"
    return None if 200 <= answer.status_code < 400 else f"{path} answered {answer.status_code}"


def _runs_once(compose_yaml: str) -> str:
    doc = yaml.safe_load(compose_yaml)
    for service in doc["services"].values():
        service["restart"] = "no"
    return yaml.safe_dump(doc, sort_keys=False)


class HealthCheck:
    def __init__(
        self,
        engine: DockerEngine,
        *,
        probe: Probe = ask,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.engine = engine
        self._probe = probe
        self._sleep = sleep
        self._clock = clock

    async def run(
        self,
        stack: str,
        compose: str,
        *,
        port: int,
        path: str,
        seconds: int,
        host: str,
        say: Callable[[str], Awaitable[None]],
        given_up: Callable[[], bool] = _never,
    ) -> None:
        """Start ``compose`` as ``stack`` and wait until it answers. The copy is always removed."""
        try:
            await say("→ starting the new version beside the old one")
            await self.engine.deploy_stack(stack, _runs_once(compose))
            await self.answers(
                stack, port=port, path=path, seconds=seconds, host=host, say=say, given_up=given_up
            )
        finally:
            await self.remove(stack)

    async def answers(
        self, stack: str, *, port: int, path: str, seconds: int, host: str,
        say: Callable[[str], Awaitable[None]], given_up: Callable[[], bool] = _never,
    ) -> None:
        """Wait until a stack that is up answers. ``given_up`` ends that within a second."""
        waiting = asyncio.ensure_future(
            self._wait(stack, port=port, path=path, seconds=seconds, host=host, say=say)
        )
        try:
            while not (await asyncio.wait({waiting}, timeout=_LOOK_UP))[0]:
                if given_up():
                    raise HealthCheckStopped
            waiting.result()
        finally:
            waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)
        await say(f"✓ {path} answered" if path else f"✓ port {port} answered")

    async def remove(self, stack: str) -> None:
        """Also after a restart (``recovery.py``). With the volumes its image made: they belong to
        this copy only, and Docker keeps them unless told."""
        try:
            await asyncio.shield(self.engine.remove_stack(stack, volumes=True))
        except DockerEngineError as exc:
            logger.warning("could not remove the health check copy %s: %s", stack, exc)

    async def _wait(
        self, stack: str, *, port: int, path: str, seconds: int, host: str,
        say: Callable[[str], Awaitable[None]],
    ) -> None:
        until = self._clock() + seconds
        problem = "it didn't start"
        while True:
            state = await self.engine.container_state(stack)
            if state.status in _STOPPED:
                for line in (await self._last_output(stack)).splitlines():
                    await say(line)
                raise HealthCheckFailed(
                    message="The new version stopped right after it started.", code=502
                )
            if state.status == "running" and state.address:
                answer = await self._probe(state.address, port, path, host)
                if answer is None:
                    return
                problem = answer
            if self._clock() >= until:
                for line in (await self._last_output(stack)).splitlines():
                    await say(line)
                raise HealthCheckFailed(
                    message=f"The new version didn't pass its health check within {seconds} seconds: {problem}.",
                    code=502,
                )
            await self._sleep(1)

    async def _last_output(self, stack: str) -> str:
        try:
            return (await self.engine.logs(stack, tail=40)).strip()
        except DockerEngineError:
            return ""
