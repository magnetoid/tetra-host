"""Measuring what apps use: what is asked of Docker, what is kept, and when."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError

from app.db import session_scope
from app.models import PluginSwitch, TenantResource, UsageDay, UsageHour
from app.modules.billing import measuring
from app.services.docker_engine import DockerEngine, DockerEngineError, Use
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401

NOON = datetime(2026, 12, 23, 12, 2, tzinfo=UTC)
HOUR = int(NOON.timestamp()) // 3600
DAY = int(NOON.timestamp()) // 86_400
MB = 1_000_000


class Docker:
    def __init__(self) -> None:
        self.uses: dict[str, Use] = {}
        self.volumes: dict[str, list[str]] = {}
        self.sizes: dict[str, int | Exception] = {}
        self.down = False
        self.meanwhile = None

    async def use_by_stack(self):
        if self.down:
            raise DockerEngineError(message="no docker", code=503)
        if self.meanwhile:
            await self.meanwhile()
        return self.uses

    async def volumes_by_stack(self):
        return self.volumes

    async def remove_named(self, prefix):
        return 0

    async def size_of_volumes(self, volumes, *, name, image):
        size = self.sizes[volumes[0]]
        if isinstance(size, Exception):
            raise size
        return size


@pytest.fixture
def docker(shop):  # noqa: F811
    return Docker()


def measure(docker, at=NOON):
    return asyncio.run(measuring.measure(docker, at))


def rows(table):
    async def read():
        async with session_scope() as session:
            return {(r.tenant_id, r.stack): r for r in await session.scalars(select(table).order_by(table.at))}

    return asyncio.run(read())


def test_rounds_are_added_up_by_hour_and_day_with_the_teams_total(docker):
    acme = asyncio.run(team_id("acme"))
    docker.uses = {"shop": Use(300, 200 * MB), "somebodys-own": Use(900, 900 * MB)}
    measure(docker)
    docker.uses = {"shop": Use(100, 400 * MB)}
    measure(docker, NOON + timedelta(minutes=5))
    for table, at in ((UsageHour, HOUR), (UsageDay, DAY)):
        kept = rows(table)
        # What runs on the server without belonging to a team isn't kept.
        assert set(kept) == {(acme, "*"), (acme, "shop")}
        for key in ((acme, "*"), (acme, "shop")):
            row = kept[key]
            assert (row.at, row.samples, row.cpu, row.memory, row.memory_most) == (at, 2, 400, 600 * MB, 400 * MB)


def test_an_app_that_stands_still_uses_nothing(docker):
    """The team's row counts the round, so that it isn't a gap."""
    acme = asyncio.run(team_id("acme"))
    assert measure(docker) == 0
    kept = rows(UsageHour)
    assert set(kept) == {(acme, "*")}
    assert (kept[acme, "*"].samples, kept[acme, "*"].memory) == (1, 0)


def test_nothing_is_counted_when_docker_doesnt_answer(docker):
    docker.down = True
    with pytest.raises(DockerEngineError):
        measure(docker)
    assert rows(UsageHour) == {}


def test_others_can_save_while_docker_is_asked(docker):
    async def somebody_saves():
        async with session_scope() as session:
            session.add(PluginSwitch(plugin_key="uptime", tenant_id="x", enabled=False))

    docker.meanwhile, docker.uses = somebody_saves, {"shop": Use(1, 1)}
    assert measure(docker) == 1


def test_an_app_that_is_removed_while_docker_is_asked_leaves_nothing_under_its_name(docker):
    """The next app of that name would get it."""
    async def removed():
        async with session_scope() as session:
            await session.execute(delete(TenantResource).where(TenantResource.external_id == "shop"))

    docker.uses, docker.meanwhile = {"shop": Use(10, 100)}, removed
    measure(docker)

    async def kept():
        async with session_scope() as session:
            return set(await session.scalars(select(UsageHour.stack)))

    assert "shop" not in asyncio.run(kept())


def test_nothing_is_kept_about_a_team_that_has_usage_off(docker):
    async def off():
        async with session_scope() as session:
            session.add(PluginSwitch(plugin_key="usage", tenant_id=await team_id("acme"), enabled=False))

    asyncio.run(off())
    docker.uses = {"shop": Use(300, 200 * MB)}
    assert measure(docker) == 0
    assert rows(UsageHour) == {}


def test_the_disk_is_measured_once_a_day_and_one_failure_stops_nobody(docker, monkeypatch):
    acme = asyncio.run(team_id("acme"))

    async def two_apps(_session):
        return {"broken": acme, "shop": acme, "empty": acme}

    monkeypatch.setattr(measuring, "stack_owners", two_apps)
    docker.volumes = {"broken": ["a"], "shop": ["b"]}
    docker.sizes = {"a": DockerEngineError(message="gone", code=502), "b": 5 * MB}
    assert asyncio.run(measuring.disk_is_due(NOON)) is True
    assert asyncio.run(measuring.disk_is_due(NOON.replace(hour=3))) is False
    asyncio.run(measuring.measure_disk(docker, NOON))
    kept = rows(UsageDay)
    assert kept[acme, "shop"].disk == 5 * MB
    assert kept[acme, "empty"].disk == 0
    # Unknown, which isn't 0.
    assert (acme, "broken") not in kept
    assert asyncio.run(measuring.disk_is_due(NOON)) is False
    assert asyncio.run(measuring.disk_is_due(NOON + timedelta(days=1))) is True


def test_a_day_goes_on_where_it_stopped(docker, monkeypatch):
    """One that can't be saved keeps nobody else waiting, and the volumes aren't all read again."""
    acme = asyncio.run(team_id("acme"))

    async def three_apps(_session):
        return {"a": acme, "b": acme, "c": acme}

    monkeypatch.setattr(measuring, "stack_owners", three_apps)
    docker.volumes = {"a": ["a"], "b": ["b"], "c": ["c"]}
    docker.sizes = {"a": 1, "b": 2, "c": 3}
    keep, read, measure_ = measuring._keep_disk, [], docker.size_of_volumes

    async def locked(team, day, stack, size):
        if stack == "b" and read.count("b") == 1:
            raise OperationalError("insert", {}, Exception("database is locked"))
        await keep(team, day, stack, size)

    async def noted(volumes, **more):
        read.append(volumes[0])
        return await measure_(volumes, **more)

    monkeypatch.setattr(measuring, "_keep_disk", locked)
    docker.size_of_volumes = noted
    asyncio.run(measuring.measure_disk(docker, NOON))
    assert read == ["a", "b", "c"]
    asyncio.run(measuring.measure_disk(docker, NOON))
    assert read == ["a", "b", "c", "b"]
    assert {stack: row.disk for (team, stack), row in rows(UsageDay).items() if team == acme} == {"a": 1, "b": 2, "c": 3}


def test_an_app_that_went_meanwhile_isnt_measured(docker, monkeypatch):
    """Docker would make its volume again, empty."""
    acme = asyncio.run(team_id("acme"))
    there = {"a": acme, "b": acme}

    async def owners(_session):
        return dict(there)

    monkeypatch.setattr(measuring, "stack_owners", owners)
    docker.volumes = {"a": ["a"], "b": ["b"]}

    async def size(volumes, **_more):
        assert volumes == ["a"]
        there.pop("b")
        docker.volumes.pop("b")
        return 1

    docker.size_of_volumes = size
    asyncio.run(measuring.measure_disk(docker, NOON))
    assert set(rows(UsageDay)) == {("*", "*"), (acme, "a")}


def test_a_round_that_misses_an_app_isnt_counted_for_its_team(docker):
    docker.uses = {"shop": None}
    assert measure(docker) == 0
    assert rows(UsageHour) == {}


def test_a_long_name_fits():
    """A preview is called after its branch. Postgres refuses what is longer than its column."""
    from app.models import PreviewEnv, TenantResource

    room = min(table.__table__.c.stack.type.length for table in (UsageHour, UsageDay))
    assert room >= PreviewEnv.__table__.c.preview_project.type.length
    assert room >= TenantResource.__table__.c.external_id.type.length


def test_old_numbers_go(docker):
    async def seed():
        async with session_scope() as session:
            for table, at in ((UsageHour, HOUR), (UsageDay, DAY)):
                for ago in (0, 89, 91, 367):
                    session.add(table(
                        tenant_id="t", stack="s", at=at - ago * (24 if table is UsageHour else 1),
                        samples=1, cpu=0, memory=0, memory_most=0,
                    ))

    asyncio.run(seed())
    asyncio.run(measuring.measure_disk(docker, NOON))

    async def left(table):
        async with session_scope() as session:
            return len((await session.scalars(select(table).where(table.tenant_id == "t"))).all())

    assert (asyncio.run(left(UsageHour)), asyncio.run(left(UsageDay))) == (2, 3)


def test_a_round_every_five_minutes_and_never_two_at_once(monkeypatch):
    begun, go_on = [], asyncio.Event()

    async def round_(now):
        begun.append(now.minute)
        await go_on.wait()

    monkeypatch.setattr(measuring, "_round", round_)

    async def play():
        for minute in range(0, 12):
            measuring.tick(NOON.replace(minute=minute))
            await asyncio.sleep(0)
            if minute == 7:  # The first one took more than five minutes.
                go_on.set()
                await asyncio.sleep(0.01)
        await measuring.stop()

    asyncio.run(play())
    assert begun == [0, 8]


def engine_that_answers(*answers):
    asked = []

    async def runner(argv, stdin=None, env=None):
        asked.append(argv[1:])
        return answers[len(asked) - 1]

    return DockerEngine(runner=runner), asked


def test_what_docker_says_is_added_up_by_stack():
    lines = [
        {"ID": "a", "Name": "web", "CPUPerc": "150.00%", "MemUsage": "100MiB / 512MiB"},
        {"ID": "b", "Name": "db", "CPUPerc": "0.55%", "MemUsage": "1.5GiB / 2GiB"},
        {"ID": "c", "Name": "alone", "CPUPerc": "9%", "MemUsage": "1MiB / 2GiB"},
    ]
    engine, asked = engine_that_answers(
        (0, "a\tshop\nb\tshop\nc\t\n", ""), (0, "\n".join(map(json.dumps, lines)), ""),
    )
    assert asyncio.run(engine.use_by_stack()) == {"shop": Use(1506, 100 * 1024**2 + 1536 * 1024**2)}
    assert len(asked) == 2


def test_what_docker_couldnt_measure_is_asked_again_and_else_unknown():
    slow = {"CPUPerc": "--", "MemUsage": "-- / --"}
    first = [
        {"ID": "a", "CPUPerc": "1%", "MemUsage": "1B / 2GiB"}, {"ID": "b", **slow},
        # Without its id, Docker says under which it was asked.
        {"ID": "", "Container": "c", **slow},
    ]
    engine, asked = engine_that_answers(
        (0, "a\tshop\nb\tshop\nc\tother\ngone\tthird\n", ""), (0, "\n".join(map(json.dumps, first)), ""),
        (0, "a\tshop\nb\tshop\nc\tother\n", ""),
        (0, "\n".join(map(json.dumps, [{"ID": "b", "CPUPerc": "2%", "MemUsage": "3B / 2GiB"}, {"ID": "c", **slow}])), ""),
    )
    # What stopped meanwhile uses nothing.
    assert asyncio.run(engine.use_by_stack()) == {"shop": Use(30, 4), "other": None}
    assert asked[3][-2:] == ["b", "c"]


def test_a_measuring_container_is_removed_before_the_data_it_reads():
    asked = []

    async def runner(argv, stdin=None, env=None):
        asked.append(argv[1:])
        return 0, "", ""

    asyncio.run(DockerEngine(runner=runner).remove_stack("shop", volumes=True))
    lines = [" ".join(a) for a in asked]
    assert lines.index("rm --force tetra-size-shop") < next(i for i, a in enumerate(lines) if " down " in a)


def test_a_volume_belongs_to_the_stack_that_made_it():
    engine, _ = engine_that_answers(
        (0, "shop_data\tshop\nlent\tshop\nimported\t\nunused\t\n", ""),
        (0, "shop\tshop_data\nother\tlent,imported,/srv/folder\n", ""),
    )
    assert asyncio.run(engine.volumes_by_stack()) == {"shop": ["lent", "shop_data"], "other": ["imported"]}


def test_volumes_are_measured_by_a_container_that_can_only_read():
    engine, asked = engine_that_answers((1, "12\t/v/0\n8\t/v/1\n", "du: a file went away"))
    size = asyncio.run(engine.size_of_volumes(["one", "two"], name="tetra-size-shop", image="alpine:3.20"))
    assert size == 20 * 1024
    line = " ".join(asked[0])
    assert "source=one,target=/v/0,readonly" in line and "--network none" in line
    engine, _ = engine_that_answers((1, "12\t/v/0\n", "du: no"))
    with pytest.raises(DockerEngineError):
        asyncio.run(engine.size_of_volumes(["one", "two"], name="tetra-size-shop", image="alpine:3.20"))
