"""GitHub is set up, and the team Acme has the app "shop", made from acme/shop."""

import asyncio
import json
from uuid import uuid4

from sqlalchemy import select, update

from app.config import get_settings
from app.db import session_scope
from app.models import Deployment
from app.models.github import GitHubLink
from app.modules.deploys import running
from app.modules.github import hearing
from app.services import github_app
from app.services.github_webhook import sign
from tests.github_fakes import SECRET, FakeGitHub, connect_by, set_up_by
from tests.plugin_people import seed_people
from tests.test_console_projects import _allow

A, B, C = "a" * 40, "b" * 40, "c" * 40


class Shop:
    def __init__(self, client, host, monkeypatch) -> None:
        self.client, self.host = client, host
        monkeypatch.setattr(get_settings(), "base_url", "https://panel.example")
        monkeypatch.setattr(get_settings(), "console_url", "https://console.example")
        monkeypatch.setattr("app.modules.github.links.WAITS", (0, 0))
        self.github = github = FakeGitHub()
        github.repo(1, "acme/shop", people={"ada": "admin", "eve": "admin"}, branches={"main": A, "next": B})
        github.repo(2, "acme/docs", people={"ada": "admin"}, branches={"main": A})
        github.install(50, "acme", 1, 2)
        monkeypatch.setattr(github_app, "TRANSPORT", github.transport)
        self.people = seed_people(client)
        asyncio.run(_allow(4))
        set_up_by(client, self.people.platform)
        assert connect_by(client, self.people.owner, github).status_code == 200
        self.host.next = A

    def call(self, method, path, body=None, who=None, **params):
        return self.client.request(method, f"/api/v1{path}", headers=who or self.people.owner, json=body, params=params)

    def make(self, number=1, name="Shop", who=None, **more):
        answer = self.call("POST", "/github/apps", {"repositoryId": number, "name": name, **more}, who)
        self.settle()
        return answer

    def settle(self) -> None:
        async def ended():
            await hearing.done()
            while tasks := list(running._background_tasks):
                await asyncio.gather(*tasks, return_exceptions=True)

        self.client.portal.call(ended)

    def send(self, event, payload, *, delivery="", secret=SECRET, installation=50):
        body = json.dumps({"installation": {"id": installation}, **payload}).encode()
        answer = self.client.post("/api/v1/webhooks/github-app", content=body, headers={
            "X-GitHub-Event": event, "X-GitHub-Delivery": delivery or str(uuid4()),
            "X-Hub-Signature-256": sign(secret, body),
        })
        return answer

    def push(self, after=B, branch="main", *, repository=1, name="acme/shop", settle=True, deleted=False, **more):
        self.host.next = after
        answer = self.send("push", {
            "ref": f"refs/heads/{branch}", "after": after, "deleted": deleted,
            "repository": {"id": repository, "full_name": name},
        }, **more)
        if settle:
            self.settle()
        return answer.status_code

    def commits(self, app="shop") -> list[str]:
        """What was built, the first one first."""
        return [one.commit[0] for one in self.host.built if one.project == app]

    def link(self, app="shop") -> GitHubLink | None:
        return one(select(GitHubLink).where(GitHubLink.project == app))

    def change(self, **values) -> None:
        do(update(GitHubLink).values(**values))

    def rows(self, app="shop") -> list[Deployment]:
        async def inside():
            async with session_scope() as session:
                return list(await session.scalars(
                    select(Deployment).where(Deployment.project == app).order_by(Deployment.created_at)
                ))

        return asyncio.run(inside())


def do(statement) -> None:
    async def inside():
        async with session_scope() as session:
            await session.execute(statement)

    asyncio.run(inside())


def one(statement):
    async def inside():
        async with session_scope() as session:
            return await session.scalar(statement)

    return asyncio.run(inside())


def add(*rows) -> None:
    async def inside():
        async with session_scope() as session:
            session.add_all(rows)

    asyncio.run(inside())

