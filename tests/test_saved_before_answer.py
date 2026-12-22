"""A change is saved before the answer goes out.

FastAPI ends a dependency that yields after the response is sent, unless it is told otherwise. Our session saves
when it ends, so whoever asked again at once could still get the old data, and a change that couldn't be saved
was answered as done.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from app.db.session import get_db_session, session_scope
from app.models import Plan
from tests.plugin_people import seed_people

PLAN = {
    "key": "tiny", "name": "Tiny", "max_apps": 1, "max_domains": 1, "cpu_millicores": 500, "mem_mb": 512, "disk_mb": 1024,
}


def test_the_change_is_there_when_the_answer_goes_out(client, monkeypatch):
    people = seed_people(client)
    found: list[int] = []
    send = Response.__call__

    async def watched(self, scope, receive, send_):
        if scope["method"] == "POST":
            async with session_scope() as other:
                found.append(await other.scalar(select(func.count()).select_from(Plan).where(Plan.key == "tiny")))
        await send(self, scope, receive, send_)

    monkeypatch.setattr(Response, "__call__", watched)
    assert client.post("/api/v1/plans", headers=people.platform, json=PLAN).status_code == 200
    assert found == [1]


def test_a_change_that_cannot_be_saved_is_not_answered_as_done(client, monkeypatch):
    people = seed_people(client)
    add, commit = AsyncSession.add, AsyncSession.commit

    def marked(self, row, **kwargs):
        self.info["plan"] = self.info.get("plan") or isinstance(row, Plan)
        add(self, row, **kwargs)

    async def refused(self):
        if self.info.get("plan"):
            raise RuntimeError("disk full")
        await commit(self)

    monkeypatch.setattr(AsyncSession, "add", marked)
    monkeypatch.setattr(AsyncSession, "commit", refused)
    answer = TestClient(client.app, raise_server_exceptions=False).post(
        "/api/v1/plans", headers=people.platform, json=PLAN
    )
    assert answer.status_code == 500


def _dependants(routes):
    for route in routes:
        if getattr(route, "dependant", None):
            yield route, route.dependant
        inner = getattr(route, "routes", None) or getattr(getattr(route, "original_router", None), "routes", None)
        if inner:
            yield from _dependants(inner)


def _sessions(dependant):
    for part in dependant.dependencies:
        if part.call is get_db_session:
            yield part
        yield from _sessions(part)


def test_every_route_saves_before_it_answers(client):
    late, count = set(), 0
    for route, dependant in _dependants(client.app.routes):
        for session in _sessions(dependant):
            count += 1
            if session.scope != "function":
                late.add(route.path)
    assert count > 200
    if late:
        pytest.fail(f"Use DB_SESSION from app.db, not Depends(get_db_session): {sorted(late)[:5]} and {len(late)} in all")
