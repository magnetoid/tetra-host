"""A server's volumes without Docker, for what fills them before a version starts."""

import asyncio

from app.services.docker_engine import DockerEngineError, StackContainer

GB = 1024**3


class Server:
    """``volumes``: what is in each. ``owner``: its stack. ``containers``: each stack's, and ``old``
    that of "shop". ``folders``: what the apps have written, by folder. ``did``: what was asked."""

    def __init__(self):
        self.volumes, self.owner, self.given = {}, {}, {}
        self.containers = {"shop": StackContainer("old", "running", {})}
        self.folders = {"/app/uploads": {"a.png"}}
        self.image, self.user, self.declared = {}, (0, 0), set()
        self.did, self.broken, self.size, self.free = [], {}, 10, 500 * GB
        self.unnamed = 0
        # What each stack was started with: its image, and its variables.
        self.started = {}

    @property
    def old(self):
        return self.containers.get("shop")

    @old.setter
    def old(self, container):
        self.containers["shop"] = container

    def _do(self, what):
        self.did.append(what)
        if what in self.broken:
            raise self.broken[what]

    async def newest_container(self, stack):
        return self.containers.get(stack)

    async def started_with(self, stack):
        return self.started.get(stack)

    async def _all_volumes(self):
        return dict(self.owner)

    async def owners_of(self, volumes):
        return {v: self.owner[v] for v in volumes if v in self.owner}

    async def make_volume(self, stack, name):
        volume = f"{stack}_{name}"
        if self.owner.setdefault(volume, stack) != stack:
            raise DockerEngineError("taken", 409)
        self.volumes.setdefault(volume, set())
        return volume

    async def unnamed_volume(self):
        self.unnamed += 1
        name = f"{self.unnamed:064x}"
        self.owner[name], self.volumes[name] = "", set()
        return name

    async def remove_volumes(self, names):
        for name in names:
            self.owner.pop(name, None)
            self.volumes.pop(name, None)
        return []

    async def is_empty(self, volume):
        return not self.volumes[volume]

    async def clear(self, volume):
        self._do("clear")
        self.volumes[volume].clear()

    async def give_to(self, volume, owner):
        self.given[volume] = owner

    async def image_user(self, image):
        return self.user

    async def declared_folders(self, image):
        return self.declared

    async def has_folder(self, container, folder):
        return folder in self.folders

    async def size_to_bring(self, container, folder):
        return self.size

    async def bring_files(self, container, folder, volume, *, enough_room):
        self.volumes[volume].add("half")
        self._do("copy")
        await asyncio.sleep(0)
        enough_room()
        self.volumes[volume].discard("half")
        self.volumes[volume] |= self.folders[folder]
        return True

    async def bring_from_image(self, image, folder, volume, *, enough_room):
        self.volumes[volume] |= self.image.get(folder, set())
        return folder in self.image

    async def stop_stack(self, stack):
        self._do("stop")

    async def start_stack(self, stack, services=None):
        self._do("start")
