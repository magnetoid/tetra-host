"""Gets the volumes of an app from Git ready before a version starts.

A new volume hides what the app has written into its folder until now, so those files are copied
into it first. What the app's container has now decides whether there is something to copy: a note
about it could be wrong after a restart of the panel or a deployment that failed halfway.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from contextlib import asynccontextmanager
from pathlib import Path

from app.services.app_turns import being_filled, standing_still, stands_still
from app.services.app_volumes import Volume
from app.services.docker_engine import DockerEngine, DockerEngineError, NoRoom, StackContainer

logger = logging.getLogger(__name__)

# What stays free on the server's disk, whatever is copied.
_SPARE = 2 * 1024**3
_RUNS = {"running", "restarting", "paused"}
_UNNAMED = re.compile(r"[0-9a-f]{64}")

Say = Callable[[str], Awaitable[None]]


def _goes_on() -> None:
    return None


async def room_for_volumes(engine: DockerEngine) -> Callable[[], int]:
    """Reads the free bytes of the disk that Docker keeps volumes on."""
    try:
        root = Path(await engine.data_root() or "/")
    except DockerEngineError:
        root = Path("/")
    folder = next((f for f in (root, *root.parents) if f.exists()), Path("/"))
    return lambda: shutil.disk_usage(folder).free


class VolumeFilling:
    def __init__(self, engine: DockerEngine, *, free: Callable[[], int]) -> None:
        self.engine = engine
        self._free = free

    async def refuse_strangers(self, stack: str, volumes: Iterable[Volume]) -> None:
        """Docker gives a volume to whoever comes with its name. Whose it is only its label says."""
        known = {v.docker_name(stack): v for v in volumes}
        for name, owner in (await self.engine._all_volumes()).items():
            mine = known.get(name)
            if (mine is None and owner == stack) or (mine and mine.attached and owner != stack):
                logger.warning("'%s' isn't deployed: the volume %s isn't its own", stack, name)
                raise DockerEngineError(
                    message="The server already has other data under the name of "
                    + (f"the volume '{mine.name}'. Use another name for it." if mine else "this app. "
                       "An admin of the platform has to look at it first."),
                    code=409,
                )

    def _room(self, check: Callable[[], None]) -> Callable[[], bool]:
        def enough() -> bool:
            check()
            return self._free() > _SPARE

        return enough

    async def _make(
        self, stack: str, image: str, volume: Volume, say: Say, check: Callable[[], None]
    ) -> None:
        """A volume without files: with what the image has in that folder, and writable for the
        app. Docker would do the first, but gives the folder back to root on the way."""
        name = await self.engine.make_volume(stack, volume.name)
        await self.engine.bring_from_image(image, volume.path, name, enough_room=self._room(check))
        user = await self.engine.image_user(image)
        if user is None:
            await say(
                f"! can't tell which user the app runs as: it may not be able to write to {volume.path}"
            )
        elif user[0] != 0:
            await self.engine.give_to(name, user)

    async def new_ones(
        self, stack: str, image: str, volumes: Iterable[Volume], *, say: Say,
        check: Callable[[], None] = _goes_on,
    ) -> None:
        """For a stack that brings no files along: a health copy or a preview."""
        for volume in volumes:
            if volume.attached:
                name = await self.engine.make_volume(stack, volume.name)
                if await self.engine.is_empty(name):
                    await self._make(stack, image, volume, say, check)

    @asynccontextmanager
    async def ready(
        self, stack: str, image: str, volumes: list[Volume], *, say: Say,
        mark_used: Callable[[list[str]], Awaitable[None]], check: Callable[[], None] = _goes_on,
    ) -> AsyncIterator[dict[str, str]]:
        """The body replaces the app's container. It gets the folders where the new version needs a
        volume without a name. ``check`` raises when the deployment has to end."""
        if stands_still(stack):
            await say("→ waiting until a backup of this app is done")
        async with standing_still(stack):
            with being_filled(stack):
                old = await self.engine.newest_container(stack)
                await self._note(stack, volumes, old, mark_used)
                bring = await self._sort(stack, image, volumes, old, say, check)
                stopped, unnamed = False, {}
                try:
                    if bring:
                        assert old is not None
                        await self._refuse_without_room(old, bring)
                        stopped = old.state in _RUNS
                        await self._bring(stack, old, bring, stopped, say, check)
                    unnamed = await self._let_go(stack, image, volumes, old)
                    check()
                    yield unnamed
                except BaseException:
                    # Whoever gives up must still leave the app as it was.
                    await asyncio.shield(self._undo(stack, volumes, old, stopped, unnamed, mark_used))
                    raise
                await mark_used([v.name for v in volumes if v.attached])
                await self._drop_replaced(volumes, old)

    @staticmethod
    async def _note(
        stack: str, volumes: list[Volume], found: StackContainer | None,
        mark_used: Callable[[list[str]], Awaitable[None]],
    ) -> None:
        has = set(found.mounts.values()) if found else set()
        if names := [v.name for v in volumes if v.docker_name(stack) in has]:
            await mark_used(names)

    async def _sort(
        self, stack: str, image: str, volumes: list[Volume], old: StackContainer | None, say: Say,
        check: Callable[[], None],
    ) -> list[Volume]:
        """Makes those that stay empty, and gives back those that files come along into."""
        there = await self.engine.owners_of([v.docker_name(stack) for v in volumes])
        bring = []
        for volume in volumes:
            name = volume.docker_name(stack)
            if not volume.attached or (old and old.mounts.get(volume.path) == name):
                continue
            await self.engine.make_volume(stack, volume.name)
            empty = name not in there or await self.engine.is_empty(name)
            if not empty and (volume.used or (old and name in old.mounts.values())):
                if old and await self.engine.has_folder(old.id, volume.path):
                    await say(
                        f"! the volume '{volume.name}' has files already, so what is in {volume.path} "
                        "now isn't copied into it"
                    )
                continue
            if not empty:  # Left by a deployment that was interrupted. No version has had it.
                await self.engine.clear(name)
            if old and await self.engine.has_folder(old.id, volume.path):
                bring.append(volume)
            else:
                await self._make(stack, image, volume, say, check)
        return bring

    async def _refuse_without_room(self, old: StackContainer, bring: list[Volume]) -> None:
        needed = max([await self.engine.size_to_bring(old.id, v.path) for v in bring])
        if self._free() - needed <= _SPARE:
            raise NoRoom(message="There isn't enough room on the server's disk for the app's files.", code=507)

    async def _bring(
        self, stack: str, old: StackContainer, bring: list[Volume], runs: bool, say: Say,
        check: Callable[[], None],
    ) -> None:
        if runs:
            await say("→ stopping the app while its files are copied")
            # Stopped, not paused: Docker wakes a paused one when it is replaced, and what it
            # writes then would be lost.
            await self.engine.stop_stack(stack)
        for volume in bring:
            await say(f"→ copying the files of {volume.path} into the volume '{volume.name}'")
            await self.engine.bring_files(
                old.id, volume.path, volume.docker_name(stack), enough_room=self._room(check)
            )

    async def _let_go(
        self, stack: str, image: str, volumes: list[Volume], old: StackContainer | None
    ) -> dict[str, str]:
        """Where the image declares a folder, Compose hands on what the old container had there,
        also a volume that was detached or moved. Only another volume in its place prevents that."""
        own = {v.docker_name(stack) for v in volumes}
        wanted = {v.path for v in volumes if v.attached}
        left = [f for f, name in (old.mounts if old else {}).items() if name in own and f not in wanted]
        if not left:
            return {}
        declared = await self.engine.declared_folders(image)
        return {folder: await self.engine.unnamed_volume() for folder in left if folder in declared}

    async def _undo(
        self, stack: str, volumes: list[Volume], old: StackContainer | None, stopped: bool,
        unnamed: dict[str, str], mark_used: Callable[[list[str]], Awaitable[None]],
    ) -> None:
        try:
            now = await self.engine.newest_container(stack)
            if old is None or now is None or now.id != old.id:
                # The old container is gone or never was: the volumes hold the only copy.
                if old is not None:
                    await mark_used([v.name for v in volumes if v.attached])
                await self._note(stack, volumes, now, mark_used)
                return
            if stopped:
                await self.engine.start_stack(stack)
            if unnamed:
                await self.engine.remove_volumes(list(unnamed.values()))
        except Exception:  # noqa: BLE001 - what went wrong before it is what the person must read
            logger.exception("'%s' couldn't be put back as it was before its deployment", stack)

    async def _drop_replaced(self, volumes: list[Volume], old: StackContainer | None) -> None:
        """Volumes without a name that the image had made where a named one is now."""
        wanted = {v.path for v in volumes if v.attached}
        gone = [
            name for folder, name in (old.mounts if old else {}).items()
            if folder in wanted and _UNNAMED.fullmatch(name)
        ]
        if gone:
            await self.engine.remove_volumes(gone)
