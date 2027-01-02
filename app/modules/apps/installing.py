"""Installing an app from the marketplace, in the background. Its deployment says how far it is."""

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager

import yaml
from sqlalchemy import delete

from app.db import session_scope
from app.models import Deployment, UnfinishedInstall
from app.models.deployment import STATUS_ERROR, STATUS_READY
from app.modules.deploys import running
from app.modules.deploys.steps import INSTALL_STEPS, StepLog
from app.services.app_catalog import AppTemplate
from app.services.app_turns import being_installed
from app.services.docker_engine import DockerEngine, DockerEngineError, Standing
from app.services.edge import public_service
from app.services.undo import undo
from app.times import utc_now

logger = logging.getLogger(__name__)

SAVE_EVERY = 1.0
LOOK_EVERY = 2.0
# For so long everything has to run without a stop.
STEADY_SECONDS = 10.0
# An app that starts before its database is ready may stop a few times first.
CHECK_SECONDS = 120.0
# One that stopped within this time at the end of the check counts as one that keeps stopping.
RECENT_SECONDS = 30.0
LAST_LINES = 20
# A Docker that hangs must not keep the name, the place and the person waiting for ever.
PULL_SECONDS = 3600.0
START_SECONDS = 900.0
ANSWER_SECONDS = 20.0
REMOVE_SECONDS = 300.0
SAVE_TRIES = 5

HIDDEN = "••••••"
STOPPED = "The installation was stopped."

# "a1b2c3 Downloading [==>   ]  3.1MB/29MB", or with a number of percent.
_PROGRESS = re.compile(r"^\s*(\S+)\s+(Downloading|Extracting|Verifying Checksum|Waiting|Pulling fs layer)\b")


def secrets_in(env: Mapping[str, str]) -> list[str]:
    """What the panel made up for the app and nobody may read in a log. The longest first."""
    open_ones = ("SERVICE_FQDN_", "SERVICE_URL_", "SERVICE_USER_")
    return sorted({v for k, v in env.items() if v and not k.startswith(open_ones)}, key=len, reverse=True)


@asynccontextmanager
async def _at_most(seconds: float, what: str) -> AsyncIterator[None]:
    try:
        async with asyncio.timeout(seconds):
            yield
    except TimeoutError as exc:
        long = f"{seconds / 60:.0f} minutes" if seconds >= 120 else f"{seconds:.0f} seconds"
        raise DockerEngineError(f"{what} took longer than {long}.", 504) from exc


class Installation:
    """``take_back`` removes everything of it from the server, and its place in the plan."""

    def __init__(
        self, engine: DockerEngine, *, tenant_id: str | None, project: str, template: AppTemplate, compose: str,
        env: dict[str, str], domain: str, record_id: str, take_back: Callable[[], Awaitable[None]],
    ) -> None:
        self.engine, self.tenant_id, self.project = engine, tenant_id, project
        self.template, self.compose, self.env, self.domain = template, compose, env, domain
        self.record_id, self._take_back = record_id, take_back
        self.deployment_id = ""
        # Why it failed, for who waits for it.
        self.problem: Exception | None = None
        self._secrets = secrets_in(env)
        self._main = public_service(compose)
        self._seen: set[tuple[str, str]] = set()
        self._started = False
        self._is_saved = False
        self.log: list[str] = []
        self.steps = StepLog(INSTALL_STEPS, log=self.log)
        self.steps.start("prepare")
        self._say_what_comes()

    def _say_what_comes(self) -> None:
        self.say(f"→ installing {self.template.name} as {self.project}")
        for name, part in (yaml.safe_load(self.compose).get("services") or {}).items():
            self.say(f"  {name}: {(part or {}).get('image', 'without an image')}")
        if self._secrets:
            self.say(f"✓ made {len(self._secrets)} password{'s' * (len(self._secrets) != 1)} for it, hidden in this log")
        if self.domain:
            self.say(f"→ its address will be {self.domain}")

    def hide(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, HIDDEN)
        return text

    def say(self, line: str) -> None:
        self.log.append(self.hide(line))

    async def _heard(self, line: str) -> None:
        """One line of Docker. Of a progress bar, which it writes many times a second, only the first."""
        line = line.rstrip()
        if bar := _PROGRESS.match(line):
            if bar.groups() in self._seen:
                return
            self._seen.add(bar.groups())
            line = f"{bar[1]} {bar[2]}"
        if line:
            self.say(line)

    async def begin(self) -> None:
        """Returns once it works by itself. Its place and its deployment are saved by then."""
        begun = asyncio.Event()
        running.start(self._run(begun), deployment_id=self.deployment_id)
        await begun.wait()

    async def finish(self) -> None:
        """Waits for the end, and raises why it failed. Who stops waiting doesn't stop it."""
        if task := running.task_of(self.deployment_id):
            await asyncio.shield(task)
        if self.problem is not None:
            raise self.problem

    async def _run(self, begun: asyncio.Event) -> None:
        with being_installed(self.project):
            begun.set()
            logger.info(
                "installing app '%s' from template '%s' (tenant %s)", self.project, self.template.slug, self.tenant_id
            )
            try:
                async with self._saved_meanwhile():
                    await self._install()
                await running.to_the_end(self._is_ready())
            except asyncio.CancelledError:
                if self._is_saved:  # It is installed. Only whoever worked here ends.
                    raise
                await self._failed(STOPPED)
                raise
            except Exception as exc:  # noqa: BLE001 — never leave an installation without an end
                self.problem = self._told(exc)
                await self._failed(str(self.problem) or type(exc).__name__)
            else:
                logger.info("app '%s' installed (domain %s)", self.project, self.domain or "none")

    def _told(self, exc: Exception) -> Exception:
        return DockerEngineError(self.hide(exc.message), exc.code) if isinstance(exc, DockerEngineError) else exc

    @asynccontextmanager
    async def _saved_meanwhile(self) -> AsyncIterator[None]:
        """Once a second. When it is over nothing of that is still on its way: the end is saved last."""
        async def save() -> None:
            saved = None
            while True:
                await asyncio.sleep(SAVE_EVERY)
                now = (len(self.log), self.steps.view())
                if now == saved:
                    continue
                try:
                    await running.to_the_end(running.write_down(self.deployment_id, self.log, steps=now[1]))
                    saved = now
                except Exception as exc:  # noqa: BLE001 — somebody else may be writing: a second later again
                    logger.warning("how far '%s' is couldn't be saved: %s", self.project, exc)

        task = asyncio.create_task(save())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.wait({task})

    async def _install(self) -> None:
        self.steps.start("download")
        async with _at_most(PULL_SECONDS, "The download"):
            await self.engine.pull_images(self.project, self.compose, self.env, self._heard)
        self.steps.start("start")
        self._started = True
        async with _at_most(START_SECONDS, "Starting it"):
            await self.engine.deploy_public_stack(self.project, self.compose, self.env, on_line=self._heard)
        self.steps.start("check")
        await self._check()
        self.steps.finish()
        self.say(f"✓ live at https://{self.domain}" if self.domain else "✓ running")

    async def _is_ready(self) -> None:
        """Saved at once: until then it counts as unfinished, and a restart would take it back."""
        async with session_scope() as session:
            row = await session.get(Deployment, self.deployment_id)
            if row is not None:
                row.status, row.live_at = STATUS_READY, utc_now()
                row.steps, row.log = self.steps.view(), "\n".join(self.log)
            await session.execute(delete(UnfinishedInstall).where(UnfinishedInstall.record_id == self.record_id))
        self._is_saved = True

    async def _failed(self, why: str) -> None:
        """The place goes back before anybody hears of the end, so that trying again finds the name free."""
        logger.warning("app install failed for '%s', taking it back: %s", self.project, why)
        if self._started and not running.panel_stops():
            await self._last_words()
        self.steps.fail()
        self.say(f"✗ {why}")
        async with self._saved_meanwhile():
            gone = await undo(self.project, self._remove)
        self.say(
            "→ what was started is removed from the server" if gone
            else "! Docker couldn't remove what was started yet. It is tried again every minute."
        )
        for left in reversed(range(SAVE_TRIES)):
            try:
                return await running.to_the_end(running.write_down(
                    self.deployment_id, self.log, status=STATUS_ERROR, error=self.hide(why)[:500],
                    steps=self.steps.view(),
                ))
            except Exception as exc:  # noqa: BLE001 — somebody else may be writing
                logger.warning("the end of '%s' couldn't be saved: %s", self.project, exc)
                if not left:
                    raise
                await asyncio.sleep(SAVE_EVERY)

    async def _remove(self) -> None:
        async with _at_most(REMOVE_SECONDS, "Removing it"):
            await self._take_back()

    async def _last_words(self) -> None:
        """What the parts that stop wrote last. They are gone in a moment, and their logs with them."""
        try:
            async with asyncio.timeout(LOOK_EVERY * 5):
                for part in await self.engine.how_it_stands(self.project):
                    fine = _runs(part) and not part.restarts or _is_done(part) or part.state == "created"
                    if not fine:
                        await self._quote(part)
        except (DockerEngineError, OSError, TimeoutError) as exc:
            logger.warning("the last lines of '%s' can't be read: %s", self.project, exc)

    async def _quote(self, part: Standing) -> None:
        lines = await self.engine.last_lines(part.id, LAST_LINES)
        self.say(f"→ the last lines of {part.name}:")
        for line in lines or ["(nothing)"]:
            self.say(f"  {part.name} | {line}")

    async def _check(self) -> None:
        """Whether the part that answers visitors really runs. It raises when that keeps stopping. What
        is only slow is left alone, and so is trouble with another part: the app's page shows it."""
        now = asyncio.get_running_loop().time
        began = steady_since = now()
        said, before, last_stop = "", None, began
        self.say("→ looking whether it keeps running")
        while True:
            try:
                async with _at_most(ANSWER_SECONDS, "Docker's answer"):
                    parts = await self.engine.how_it_stands(self.project)
            except DockerEngineError as exc:
                logger.warning("how '%s' stands isn't known: %s", self.project, exc)
                parts = []
            if parts and (words := ", ".join(_words(p) for p in parts)) != said:
                said = words
                self.say(f"  {words}")
            stops = {p.id: p.restarts for p in parts}
            main = next((p for p in parts if p.name == self._main), None)
            if stops != before:
                if before and main and main.restarts > before.get(main.id, 0):
                    last_stop = now()
                before, steady_since = stops, now()
            over = main is not None and main.state in ("exited", "dead") and not _is_done(main)
            if not parts or not (over or all(_runs(p) or _is_done(p) for p in parts)):
                steady_since = now()
            if now() - steady_since >= STEADY_SECONDS:
                if over:
                    raise DockerEngineError(f"{main.name} stopped with an error ({main.exit_code}).", 502)
                return
            if now() - began >= CHECK_SECONDS:
                break
            await asyncio.sleep(LOOK_EVERY)

        if not parts:
            return self.say("! Docker doesn't say how it is. Look at the app's page in a minute.")
        # An app may stop for as long as its database isn't there.
        waits = any(_is_slow(p) for p in parts if p.name != self._main)
        keeps_stopping = main is not None and (
            main.state in ("restarting", "exited", "dead") and not _is_done(main)
            or main.restarts > 0 and now() - last_stop < RECENT_SECONDS
        )
        if keeps_stopping and not waits:
            raise DockerEngineError(f"{main.name} keeps stopping.", 502)
        for part in parts:
            if not (_runs(part) or _is_done(part) or _is_slow(part)):
                self.say(f"! {_words(part)}")
        if any(map(_is_slow, parts)):
            self.say("! It is still starting, and goes on by itself. Look at the app's page in a minute.")


def _runs(part: Standing) -> bool:
    return part.state == "running" and part.health in ("", "healthy")


def _is_slow(part: Standing) -> bool:
    return part.state == "created" or part.state == "running" and part.health == "starting"


def _is_done(part: Standing) -> bool:
    """It had one thing to do, such as preparing the database."""
    return part.state == "exited" and part.exit_code == 0


def _words(part: Standing) -> str:
    """Such as "web starts" or "web stopped with an error (1), started again 3 times"."""
    if _is_done(part):
        how = "is done"
    elif part.state == "running":
        how = {"starting": "starts", "unhealthy": "runs, but its own check fails"}.get(part.health, "runs")
    elif part.state == "created":
        how = "waits"
    elif part.state == "restarting" or part.exit_code:
        how = f"stopped with an error ({part.exit_code})"
    else:
        how = f"is {part.state or 'unknown'}"
    again = f", started again {part.restarts} time{'s' * (part.restarts != 1)}" if part.restarts else ""
    return f"{part.name} {how}{again}"
