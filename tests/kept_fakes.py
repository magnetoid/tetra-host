"""The volumes of a server without Docker, and which stack made them."""

import re
from types import SimpleNamespace

import pytest

from app.services.docker_engine import DockerEngine, DockerEngineError


@pytest.fixture
def volumes(monkeypatch):
    """``volumes.there`` is each volume with the stack in its Compose label, "" for none.
    ``volumes.mounted`` holds what a stack's containers use. ``silent`` makes Docker say nothing
    from the moment a stack is gone, and ``stuck`` holds volumes that can't be removed."""
    state = SimpleNamespace(there={}, mounted={}, silent=False, stuck=set(), removed=[], down=[])
    real = DockerEngine._docker

    async def docker(self, *args, stdin=None, env=None):
        if args[:2] == ("volume", "rm"):
            if args[2] in state.stuck or args[2] not in state.there:
                raise DockerEngineError(f"{args[2]}: volume is in use or gone", 502)
            state.removed.append(args[2])
            del state.there[args[2]]
            return ""
        return await real(self, *args, stdin=stdin, env=env)

    async def all_volumes(self):
        if state.silent and state.down:
            raise DockerEngineError("Docker didn't answer", 503)
        return dict(state.there)

    async def names_in_use(self):
        return {stack for stack in (await all_volumes(self)).values() if stack}

    async def left_under(self, stack):
        return set(), {name for name, owner in state.there.items() if owner == stack}

    async def stack_mounts(self, project):
        return [{"type": "volume", "name": name} for name in state.mounted.get(project, [])]

    async def remove_stack(self, project, *, volumes=False):
        state.down.append((project, volumes))
        state.mounted.pop(project, None)
        if volumes:  # Compose passes over volumes that it didn't make, and those with random names.
            for name in [n for n, stack in state.there.items() if stack == project]:
                if name not in state.stuck and not re.fullmatch(r"[0-9a-f]{64}", name):
                    del state.there[name]
        return {"ok": True, "project": project}

    monkeypatch.setattr(DockerEngine, "_docker", docker)
    monkeypatch.setattr(DockerEngine, "_all_volumes", all_volumes)
    monkeypatch.setattr(DockerEngine, "names_in_use", names_in_use)
    monkeypatch.setattr(DockerEngine, "left_under", left_under)
    monkeypatch.setattr(DockerEngine, "stack_mounts", stack_mounts)
    monkeypatch.setattr(DockerEngine, "remove_stack", remove_stack)
    return state
