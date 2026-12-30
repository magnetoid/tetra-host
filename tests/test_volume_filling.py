"""The files of an app come along into a new volume, and none is lost on the way."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.db import session_scope
from app.modules.apps.service import AppsService
from app.services.app_turns import refuse_while_filled, standing_still
from app.services.app_volumes import Volume
from app.services.docker_engine import DockerEngine, DockerEngineError, StackContainer
from app.services.volume_filling import VolumeFilling, room_for_volumes
from tests.volume_fakes import GB, Server

UPLOADS = Volume("uploads", "/app/uploads")
USED = Volume("uploads", "/app/uploads", used=True)
NAME = "shop_uploads"


@pytest.fixture
def server():
    return Server()


class Try:
    def __init__(self, server, *volumes, **more):
        self.server, self.volumes, self.more = server, list(volumes), more
        self.said, self.used, self.copying, self.unnamed = [], [], [], None

    async def go(self, swap=None):
        async def say(line):
            self.said.append(line)

        async def mark_used(names):
            self.used += names

        async def mark_copying(names, copying):
            self.copying.append((sorted(names), copying))

        async def body():
            self.server.did.append("swap")
            self.server.old = StackContainer(
                "new", "running", {v.path: v.docker_name("shop") for v in self.volumes if v.attached}
            )

        filling = VolumeFilling(self.server, free=lambda: self.server.free)
        async with filling.ready(
            "shop", "shop:2", self.volumes, say=say, mark_used=mark_used,
            mark_copying=mark_copying, **self.more
        ) as self.unnamed:
            await (swap or body)()
        return self


def go(server, *volumes, swap=None, **more):
    return asyncio.run(Try(server, *volumes, **more).go(swap))


def _at(folder):
    return StackContainer("old", "running", {folder: NAME} if folder else {})


TABLE = {  # container, what the volume holds (None: Docker has none), the row, what it holds afterwards
    "no container at all": (None, None, UPLOADS, set()),
    # The swap was cut off after the old container was gone: this is the only copy.
    "no container, and an interrupted try": (None, {"half"}, UPLOADS, {"half"}),
    "no container, and files that count": (None, {"kept"}, USED, {"kept"}),
    "it has the volume there": (_at("/app/uploads"), {"kept"}, USED, {"kept"}),
    "it has the volume there, empty": (_at("/app/uploads"), set(), USED, set()),
    "at another folder, empty": (_at("/old"), set(), USED, {"a.png"}),
    "at another folder, with files": (_at("/old"), {"kept"}, UPLOADS, {"kept"}),
    "used, with files": (_at(""), {"kept"}, USED, {"kept"}),
    "used, but empty": (_at(""), set(), USED, {"a.png"}),
    "used, but Docker has no such volume": (_at(""), None, USED, {"a.png"}),
    "new": (_at(""), None, UPLOADS, {"a.png"}),
    "an interrupted copy": (_at(""), {"half", "old.png"}, UPLOADS, {"a.png"}),
}


@pytest.mark.parametrize("case", TABLE)
def test_when_files_come_along(server, case):
    server.old, holds, row, afterwards = TABLE[case]
    if holds is not None:
        server.volumes[NAME], server.owner[NAME] = set(holds), "shop"
    tried = go(server, row)
    assert server.volumes[NAME] == afterwards
    assert ("copy" in server.did) == (afterwards == {"a.png"})
    left = TABLE[case][0] and holds == {"kept"} and "there" not in case
    assert any("isn't copied" in line for line in tried.said) == bool(left)


def test_the_app_is_stopped_before_the_copy_and_not_started_again_before_the_swap(server):
    tried = go(server, UPLOADS)
    assert server.did == ["stop", "copy", "swap"]
    assert tried.used == ["uploads"]


@pytest.mark.parametrize("state, starts", [
    ("running", True), ("restarting", True), ("paused", True), ("exited", False), ("dead", False),
])
def test_files_come_along_whatever_the_app_is_doing(server, state, starts):
    server.old = StackContainer("old", state, {})

    async def fails():
        raise DockerEngineError("no")

    with pytest.raises(DockerEngineError):
        go(server, UPLOADS, swap=fails)
    assert server.did == (["stop", "copy", "start"] if starts else ["copy"])


def test_an_app_without_files_to_bring_isnt_stopped(server):
    server.folders = {}
    go(server, UPLOADS)
    assert server.did == ["swap"] and server.volumes[NAME] == set()


def test_a_failed_copy_starts_the_app_again(server):
    server.broken["copy"] = DockerEngineError("no space")
    with pytest.raises(DockerEngineError):
        go(server, UPLOADS)
    assert server.did == ["stop", "copy", "start"]


def test_a_cancelled_copy_starts_the_app_again(server):
    server.broken["copy"] = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        go(server, UPLOADS)
    assert server.did[-1] == "start"


def test_after_a_failed_swap_the_next_try_brings_the_newest_files(server):
    async def fails():
        raise DockerEngineError("no")

    tried = Try(server, UPLOADS)
    with pytest.raises(DockerEngineError):
        asyncio.run(tried.go(fails))
    assert tried.used == []
    server.folders["/app/uploads"] = {"a.png", "b.png"}
    go(server, UPLOADS)
    assert server.volumes[NAME] == {"a.png", "b.png"}


@pytest.mark.parametrize("left", [None, StackContainer("new", "exited", {"/app/uploads": NAME})])
def test_files_are_safe_when_the_swap_fails_after_the_old_container_is_gone(server, left):
    async def fails():
        server.old = left
        raise DockerEngineError("no")

    tried = Try(server, UPLOADS)
    with pytest.raises(DockerEngineError):
        asyncio.run(tried.go(fails))
    assert set(tried.used) == {"uploads"} and "start" not in server.did
    # Detached, deployed, and attached again.
    server.old, server.folders = _at(""), {"/app/uploads": {"other"}}
    go(server, USED)
    assert server.volumes[NAME] == {"a.png"}


def test_what_the_running_version_has_counts_also_when_it_is_detached(server):
    server.old, server.owner[NAME], server.volumes[NAME] = _at("/app/uploads"), "shop", {"kept"}
    assert go(server, Volume("uploads", "/app/uploads", attached=False)).used == ["uploads"]
    assert server.volumes[NAME] == {"kept"}


def test_a_new_volume_has_the_images_files_and_belongs_to_its_user(server):
    server.old, server.image, server.user = None, {"/app/uploads": {"logo.png"}}, (1000, 1000)
    go(server, UPLOADS)
    assert server.volumes[NAME] == {"logo.png"} and server.given == {NAME: (1000, 1000)}


def test_the_owner_that_the_image_gave_stays_for_root(server):
    server.old = None
    go(server, UPLOADS)
    assert server.given == {}


def test_files_that_came_along_keep_their_owners(server):
    server.user = (1000, 1000)
    go(server, UPLOADS)
    assert server.given == {}


def test_an_unknown_user_is_said_in_the_log_and_goes_on(server):
    server.old, server.user = None, None
    assert any("which user" in line for line in go(server, UPLOADS).said)
    assert server.did == ["swap"]


@pytest.mark.parametrize("free", [GB, 2 * GB + 5])
def test_too_little_room_fails_before_the_app_is_stopped(server, free):
    server.free = free
    with pytest.raises(DockerEngineError) as problem:
        go(server, UPLOADS)
    assert problem.value.code == 507 and server.did == []


def test_a_volume_of_the_same_name_from_another_team_is_never_touched(server):
    server.owner["blog_x_db"], server.volumes["blog_x_db"] = "blog", {"theirs"}
    filling = VolumeFilling(server, free=lambda: server.free)
    mine = Volume("db", "/data")
    with pytest.raises(DockerEngineError) as problem:
        asyncio.run(filling.refuse_strangers("blog_x", [mine]))
    assert problem.value.code == 409
    # One that isn't attached is in nobody's way.
    asyncio.run(filling.refuse_strangers("blog_x", [Volume("db", "/data", attached=False)]))
    assert server.volumes["blog_x_db"] == {"theirs"}


def test_data_nobody_knows_of_under_the_apps_name_stops_it(server):
    server.owner["shop_old"] = "shop"
    filling = VolumeFilling(server, free=lambda: server.free)
    with pytest.raises(DockerEngineError):
        asyncio.run(filling.refuse_strangers("shop", [UPLOADS]))
    asyncio.run(filling.refuse_strangers("shop", [Volume("old", "/old", attached=False)]))


@pytest.mark.parametrize("volume", [
    Volume("uploads", "/app/uploads", attached=False), Volume("uploads", "/srv", used=True),
])
def test_a_detached_volume_leaves_a_folder_that_the_image_declares(server, volume):
    server.old, server.owner[NAME], server.volumes[NAME] = _at("/app/uploads"), "shop", {"kept"}
    server.declared = {"/app/uploads", "/data"}
    tried = go(server, volume)
    assert list(tried.unnamed) == ["/app/uploads"] and server.owner[tried.unnamed["/app/uploads"]] == ""
    server.old, server.declared = _at("/app/uploads"), {"/data"}
    assert go(server, volume).unnamed == {}


def test_an_unnamed_volume_that_was_replaced_goes(server):
    old = "e" * 64
    server.old, server.owner[old] = StackContainer("old", "running", {"/app/uploads": old, "/x": "f" * 64}), ""
    server.owner["f" * 64] = ""
    go(server, UPLOADS)
    assert old not in server.owner and "f" * 64 in server.owner


def test_a_copy_into_a_volume_with_files_that_was_cut_off_is_made_again(server):
    """First put at a folder without files, then moved to the one that has them."""
    server.old, server.owner[NAME], server.volumes[NAME] = _at("/wrong"), "shop", set()
    server.broken["copy"] = DockerEngineError("no space")
    tried = Try(server, USED)
    with pytest.raises(DockerEngineError):
        asyncio.run(tried.go())
    assert tried.copying == [(["uploads"], True)] and server.volumes[NAME] == {"half"}
    server.broken.clear()
    server.folders["/app/uploads"], server.volumes[NAME] = {"a.png", "b.png"}, {"half", "older"}
    again = go(server, Volume("uploads", "/app/uploads", used=True, copying=True))
    # Not cleared: a version could have written into it at the other folder.
    assert server.volumes[NAME] == {"a.png", "b.png", "older"} and "clear" not in server.did
    assert again.copying[-1] == (["uploads"], False)


def test_a_finished_copy_isnt_made_again_once_its_source_is_gone(server):
    async def fails():
        server.old = None
        raise DockerEngineError("no")

    tried = Try(server, UPLOADS)
    with pytest.raises(DockerEngineError):
        asyncio.run(tried.go(fails))
    assert tried.used == ["uploads"] and tried.copying == [(["uploads"], True), (["uploads"], False)]


def test_the_app_is_started_again_also_when_docker_doesnt_say_what_there_is(server):
    async def silent(stack):
        raise DockerEngineError("Docker didn't answer", 503)

    async def fails():
        server.newest_container = silent
        raise DockerEngineError("no")

    tried = Try(server, UPLOADS)
    with pytest.raises(DockerEngineError, match="no"):
        asyncio.run(tried.go(fails))
    assert server.did[-1] == "start"
    # Perhaps it is the only copy now, so it is never cleared, and perhaps not, so it is made again.
    assert tried.used == ["uploads"] and tried.copying == [(["uploads"], True)]


@pytest.mark.parametrize("failures", [1, 9])
def test_an_app_that_doesnt_start_again_is_tried_twice_and_then_said(server, failures, monkeypatch):
    monkeypatch.setattr("app.services.volume_filling.AGAIN_SECONDS", 0)
    server.broken["copy"] = DockerEngineError("no space")
    start, left = server.start_stack, [failures]

    async def stubborn(stack, services=None):
        await start(stack)
        left[0] -= 1
        if left[0] >= 0:
            raise DockerEngineError("Docker is busy")

    server.start_stack = stubborn
    tried = Try(server, UPLOADS)
    with pytest.raises(DockerEngineError, match="no space"):
        asyncio.run(tried.go())
    assert server.did.count("start") == 2
    assert any("couldn't be started again" in line for line in tried.said) == (failures == 9)


@pytest.mark.parametrize("what", ["mark_used", "remove_volumes"])
def test_a_version_that_took_over_isnt_failed_by_what_is_noted_after_it(server, what):
    old = "e" * 64
    server.old, server.owner[old] = StackContainer("old", "running", {"/app/uploads": old}), ""
    tried = Try(server, UPLOADS)

    async def fails(*_):
        raise DockerEngineError("busy")

    async def swapped():
        server.did.append("swap")
        server.old = StackContainer("new", "running", {"/app/uploads": NAME})
        if what == "remove_volumes":
            server.remove_volumes = fails
        else:
            tried.used = None  # `+=` on it raises

    asyncio.run(tried.go(swapped))
    assert "start" not in server.did


def test_a_restart_that_is_under_way_is_waited_for_before_the_app_is_stopped(server, client, monkeypatch):
    """It would start the app again while its files are copied."""
    apps = AppsService(None)

    async def fine(*_):
        pass

    async def restart(self, project):
        server.did.append("restarting")
        await asyncio.sleep(0.05)
        server.did.append("restarted")

    monkeypatch.setattr(apps, "_require_actions", lambda: None)
    monkeypatch.setattr(apps, "_ensure_app_access", fine)
    monkeypatch.setattr(DockerEngine, "restart_stack", restart)

    async def work():
        async with session_scope() as session:
            pressed = asyncio.create_task(apps.control_for_tenant(session, "t", "shop", "restart"))
            while not server.did:
                await asyncio.sleep(0)
            await Try(server, UPLOADS).go()
            await pressed

    asyncio.run(work())
    assert server.did == ["restarting", "restarted", "stop", "copy", "swap"]


def test_who_is_told_to_stop_stops_the_copy(server):
    class Removed(Exception):
        pass

    def check():
        if "copy" in server.did:
            raise Removed

    with pytest.raises(Removed):
        go(server, UPLOADS, check=check)
    assert "swap" not in server.did


def test_start_stop_and_restart_are_refused_until_the_swap_is_checked(server, client, monkeypatch):
    refused = []

    async def body():
        apps = AppsService(None)
        monkeypatch.setattr(apps, "actions_enabled", True, raising=False)
        monkeypatch.setattr(apps, "_require_actions", lambda: None)

        async def fine(*_):
            pass

        monkeypatch.setattr(apps, "_ensure_app_access", fine)
        for action in ("start", "stop", "restart"):
            with pytest.raises(DockerEngineError) as problem:
                await apps.control_for_tenant(None, "t", "shop", action)
            refused.append((problem.value.code, str(problem.value)))

    go(server, UPLOADS, swap=body)
    assert refused == [(409, "shop is being deployed. Try again when that is done.")] * 3
    refuse_while_filled("shop")


def test_whoever_else_has_the_app_stand_still_is_waited_for(server):
    async def work():
        tried = Try(server, UPLOADS)
        async with standing_still("shop"):
            task = asyncio.create_task(tried.go())
            await asyncio.sleep(0.05)
            assert server.did == [] and any("backup" in line for line in tried.said)
        await task

    asyncio.run(work())
    assert server.did == ["stop", "copy", "swap"]


def test_new_ones_are_made_for_a_copy_and_left_alone_when_they_hold_something(server):
    said = []

    async def say(line):
        said.append(line)

    server.image, server.user = {"/app/uploads": {"logo.png"}}, (33, 33)
    filling = VolumeFilling(server, free=lambda: server.free)
    volumes = [USED, Volume("off", "/off", attached=False)]
    asyncio.run(filling.new_ones("shop_next-1", "shop:2", volumes, say=say))
    assert server.volumes == {"shop_next-1_uploads": {"logo.png"}}
    assert server.given == {"shop_next-1_uploads": (33, 33)}
    server.volumes["shop_next-1_uploads"] = {"written"}
    asyncio.run(filling.new_ones("shop_next-1", "shop:3", volumes, say=say))
    assert server.volumes["shop_next-1_uploads"] == {"written"} and server.did == []


@pytest.mark.parametrize("answer", [(0, "{root}/docker\n", ""), (0, "\n", ""), (1, "", "no docker")])
def test_the_room_is_read_from_dockers_own_disk(tmp_path, answer, monkeypatch):
    """The panel may not look into Docker's folder, and a wrong answer must not stop a deployment."""
    code, out, err = answer
    asked = []

    def usage(folder):
        asked.append(folder)
        return SimpleNamespace(free=7)

    async def docker(argv, stdin, env):
        return code, out.format(root=tmp_path), err

    monkeypatch.setattr("app.services.volume_filling.shutil.disk_usage", usage)
    assert asyncio.run(room_for_volumes(DockerEngine(runner=docker)))() == 7
    assert asked == [tmp_path if "root" in out else Path("/")]
