"""Which folders an app from Git keeps: names, folders, and whose they are."""

import asyncio

import pytest
import sqlalchemy as sa

from app.db import session_scope
from app.models import AppVolume
from app.services.app_volumes import AppVolumes, Volume, VolumeProblem, clean_name, clean_path
from app.services.deployment_history import forget_app, remove_app_data

TEAM, OTHER = "team-a", "team-b"


@pytest.fixture(autouse=True)
def _database(client):
    pass


def do(method, *args, team=TEAM, app="shop"):
    async def run():
        async with session_scope() as session:
            return await getattr(AppVolumes(session), method)(team, app, *args)

    return asyncio.run(run())


def names(**who) -> list[str]:
    return [v.name for v in do("all", **who)]


def refused(code, method, *args, **who) -> str:
    with pytest.raises(VolumeProblem) as problem:
        do(method, *args, **who)
    assert problem.value.status_code == code
    return problem.value.message


@pytest.mark.parametrize("path", [
    "", "/", "//", "app", "/app/../etc", "/app/./x", "/a,b", "/a:b", "/a$b", "/a\nb", "/" + "a" * 200,
    "/etc", "/etc/", "/usr/lib/x", "/proc/1", "/sys", "/dev/shm", "/bin", "/lib",
])
def test_folders_that_cant_be_kept(path):
    with pytest.raises(VolumeProblem) as problem:
        clean_path(path)
    assert problem.value.status_code == 422


def test_a_folder_is_written_one_way():
    assert clean_path(" /app//uploads/ ") == "/app/uploads"
    assert clean_path("/library") == "/library"


@pytest.mark.parametrize("name", ["", "Up", "a_b", "-a", "a" * 31, "a b", "a\n"])
def test_names_that_arent_allowed(name):
    with pytest.raises(VolumeProblem) as problem:
        clean_name(name)
    assert problem.value.status_code == 422


def test_dockers_name_of_a_volume():
    assert Volume("uploads", "/app/uploads").docker_name("shop") == "shop_uploads"


def test_what_is_added_is_attached_and_not_used_yet():
    assert do("add", "uploads", "/app/uploads/") == Volume("uploads", "/app/uploads", used=False, attached=True)
    do("add", "data", "/data")
    assert names() == ["data", "uploads"]


@pytest.mark.parametrize("folder", ["/app/data", "/app/data/x", "/app"])
def test_two_volumes_cant_share_or_nest_folders(folder):
    do("add", "data", "/app/data")
    assert "data" in refused(422, "add", "more", folder)
    do("add", "more", "/app/database")
    refused(422, "move", "more", folder)
    assert do("move", "more", "/srv").path == "/srv"
    assert do("move", "data", "/app/data/deeper").path == "/app/data/deeper"


def test_a_detached_volume_doesnt_hold_its_folder():
    do("add", "old", "/data")
    assert do("detach", "old").attached is False
    do("add", "new", "/data")
    refused(422, "attach", "old")
    do("move", "old", "/data/x")
    do("move", "new", "/srv")
    assert do("attach", "old").attached is True


def test_the_eleventh_is_refused_and_detached_ones_count():
    for n in range(10):
        do("add", f"v{n}", f"/v{n}")
    do("detach", "v0")
    refused(409, "add", "more", "/more")


def test_a_name_is_used_once_also_while_detached():
    do("add", "data", "/data")
    do("detach", "data")
    refused(409, "add", "data", "/srv")


def test_only_a_detached_one_can_be_forgotten():
    do("add", "data", "/data")
    refused(409, "forget", "data")
    do("detach", "data")
    do("forget", "data")
    assert names() == []


def test_used_stays():
    do("add", "data", "/data")
    do("add", "more", "/more")
    do("mark_used", ["data", "not-there"])
    do("detach", "data")
    assert [(v.name, v.used) for v in do("all")] == [("data", True), ("more", False)]


def test_a_copy_is_noted_until_it_is_done():
    do("add", "data", "/data")
    do("mark_copying", ["data"], True)
    do("mark_copying", ["data"], False, team=OTHER)
    assert do("all")[0].copying is True
    do("mark_copying", ["data"], False)
    assert do("all")[0].copying is False


def test_another_team_sees_and_changes_nothing():
    do("add", "data", "/data")
    assert names(team=OTHER) == [] and names(app="blog") == []
    do("mark_used", ["data"], team=OTHER)
    for method, more in [("move", ["/x"]), ("detach", []), ("attach", []), ("forget", [])]:
        refused(404, method, "data", *more, team=OTHER)
    assert do("all") == [Volume("data", "/data", used=False, attached=True)]
    do("add", "data", "/data", team=OTHER)


def test_removing_the_app_forgets_them_and_a_new_first_deploy_doesnt():
    do("add", "data", "/data")
    do("add", "data", "/data", app="blog")

    async def run(what):
        async with session_scope() as session:
            await what(session, TEAM, "shop")

    asyncio.run(run(forget_app))
    assert names() == ["data"]
    asyncio.run(run(remove_app_data))
    assert names() == [] and names(app="blog") == ["data"]


def test_the_migration_goes_up_down_and_up_again(tmp_path):
    from alembic import command
    from tests.test_alembic import _alembic_config

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    config = _alembic_config()

    def run(step, revision):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            step(config, revision)

    def columns():
        found = sa.inspect(engine)
        return {c["name"] for c in found.get_columns("app_volumes")} if found.has_table("app_volumes") else None

    AppVolume.__table__.create(engine)
    run(command.stamp, "0031_deploy_keys")
    run(command.upgrade, "0032_app_volumes")
    wanted = {column.name for column in AppVolume.__table__.columns}
    assert columns() == wanted
    run(command.downgrade, "0031_deploy_keys")
    assert columns() is None
    run(command.upgrade, "0032_app_volumes")
    assert columns() == wanted
