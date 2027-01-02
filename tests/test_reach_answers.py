"""What the open endpoints say to somebody who was given only some projects: nothing of the others, no
value of a variable, and for mail alone only the project's name."""

import asyncio
import json

import pytest
from sqlalchemy import select, update

from app.db import session_scope
from app.models import (
    AdminUser,
    Domain,
    Environment,
    ManagedDatabase,
    ScheduledJob,
    UptimeMonitor,
    WorkspaceApp,
)
from app.models.domain import DOMAIN_VERIFIED
from app.modules.deploys import log_stream
from app.services.reach import RULES
from tests.deploy_fakes import host  # noqa: F401
from tests.mail_fakes import cloudflare, mailcow  # noqa: F401
from tests.plugin_people import seed_people, team_id
from tests.reach_people import BLOG_MAIL, MEMBER, NOWHERE, SHOP_MAIL, _still, give, two_projects
from tests.test_console_projects import shop  # noqa: F401
from tests.test_plugin_guards import API
from tests.test_reach_rules import At

VALUES = ("plain-value-nobody-sees", "secret-value-nobody-sees")


@pytest.fixture
def team(client, shop, mailcow, cloudflare):  # noqa: F811
    team = two_projects(client, shop, mailcow)
    for key, value, secret in (("PLAIN", VALUES[0], False), ("TOKEN", VALUES[1], True)):
        said = client.put(
            f"{API}/console/projects/shop/variables", headers=team.people.owner,
            json={"variables": [{"key": key, "value": value, "secret": secret}]},
        )
        assert said.status_code == 200, said.text

    async def marks():
        """Something of everything that the person wasn't given: in Blog, and in no project."""
        async with session_scope() as session:
            mine = await team_id("acme")
            session.add(Domain(
                tenant_id=mine, project=team.blog["app"], hostname=BLOG_MAIL, status=DOMAIN_VERIFIED, token="t",
            ))
            # Opens Shop's app, and nobody has put its mail into Shop.
            session.add(Domain(
                tenant_id=mine, project=team.shop["app"], hostname=f"www.{NOWHERE}", status=DOMAIN_VERIFIED, token="t",
            ))
            for project in (team.ids["blog"], None):
                session.add(UptimeMonitor(tenant_id=mine, project_id=project, name="blog-check", url="https://blog.example"))
                session.add(ScheduledJob(tenant_id=mine, project_id=project, name="blog-job", url="https://blog.example"))
            env = await session.scalar(select(Environment.id).where(Environment.project_id == team.ids["blog"]))
            session.add(ManagedDatabase(tenant_id=mine, name="blogdata", engine="postgres", project="tdb-blogdata", environment_id=env))
            session.add(WorkspaceApp(
                tenant_id=mine, environment_id=env, kind="database", driver="engine", external_id="tdb-blogdata", name="blogdata",
            ))

    asyncio.run(marks())
    return team


def asked(client, team, *, needs=("own", "filtered", "look", "mail", "any")) -> dict[str, str]:
    mine = At(team, "shop", SHOP_MAIL)
    return {
        operation: mine.ask(client, team.people.member, operation).text
        for operation, rule in RULES.items() if operation.startswith("GET ") and rule.need in needs
    }


def test_no_answer_names_what_they_dont_have(client, team):
    give(look=["shop"], mail=["shop"])
    for operation, text in asked(client, team).items():
        if "mail" not in operation:
            text = text.replace(f"www.{NOWHERE}", "")  # An address of Shop's own app.
        # Who deployed something in their project is part of it. Addresses of people aren't.
        # Every app of these tests comes from the same repository, Shop's too.
        text = text.replace("github.com/example/blog.git", "")
        for mark in ("blog", NOWHERE, "owner@acme", "admin@acme"):
            assert mark.lower() not in text.lower(), (operation, mark, text)
    # The same is found when everything is asked for, so the marks are where they should be.
    everything = client.get(f"{API}/console/projects", headers=team.people.owner).text
    assert "blog" in everything


def test_looking_shows_no_secret(client, team):
    path = f"{API}/console/projects/shop/variables"
    assert VALUES[0] in client.get(path, headers=team.people.owner).text
    give(look=["shop"], mail=["shop"])
    for operation, text in asked(client, team).items():
        for value in VALUES:
            assert value not in text, operation
    seen = client.get(path, headers=team.people.member).json()
    assert [(v["key"], v["value"], v["secret"]) for v in seen["variables"]] == [("PLAIN", None, True), ("TOKEN", None, True)]
    assert (seen["readOnly"], seen["references"]) == (True, [])


def test_only_mail_shows_the_name_and_the_mail(client, team):
    give(mail=["shop"])
    headers = team.people.member
    [listed] = client.get(f"{API}/console/projects", headers=headers).json()
    assert (listed["slug"], listed["name"], listed["access"]) == ("shop", "Shop", "mail")
    assert (listed["deployments"], listed["problems"], listed["address"], listed["mainApp"]) == ([], [], None, None)
    for env in ("production", "staging-that-is-not-there"):
        detail = client.get(f"{API}/console/projects/shop", headers=headers, params={"env": env}).json()
        assert (detail["name"], detail["access"], detail["environment"]["slug"]) == ("Shop", "mail", "production")
        assert (detail["services"], detail["live"], detail["mainApp"], detail["keptData"]) == ([], None, None, [])
    mail = client.get(f"{API}/console/projects/shop/mail", headers=headers).json()
    assert [d["name"] for d in mail["domains"]] == [SHOP_MAIL]


def test_what_each_project_is_to_them_is_said(client, team):
    give(look=["shop", "blog"], mail=["blog"])
    listed = client.get(f"{API}/console/projects", headers=team.people.member).json()
    assert [(p["slug"], p["access"]) for p in listed] == [("blog", "look_and_mail"), ("shop", "look")]
    everybody = client.get(f"{API}/console/projects", headers=team.people.owner).json()
    assert {p["access"] for p in everybody} == {"all"}


def test_mail_without_a_project_is_left_out(client, team):
    """Though the domain opens an app of the project: that is a guess, and the owner is asked instead."""
    path = f"{API}/console/projects/shop/mail"
    whole = client.get(path, headers=team.people.owner).json()
    assert {d["name"] for d in whole["domains"]} == {SHOP_MAIL, NOWHERE}
    give(mail=["shop"])
    seen = client.get(path, headers=team.people.member).json()
    assert ([d["name"] for d in seen["domains"]], seen["unlinked"], seen["canSetUp"]) == ([SHOP_MAIL], [], [])


def change_mail(client, headers, team, domain: str) -> list[int]:
    at = At(team, "shop", domain)
    return [
        at.ask(client, headers, operation).status_code
        for operation in ("POST /mail/mailboxes", "PATCH /mail/mailboxes/{username}", "POST /mail/aliases",
                          "POST /mail/quarantine/actions", "DELETE /mail/aliases/{alias_id}")
    ]


def test_who_looks_after_mail_changes_only_that_mail(client, team):
    give(mail=["shop"])
    assert change_mail(client, team.people.member, team, SHOP_MAIL) == [200] * 5
    assert f"new@{SHOP_MAIL}" in team.mailcow.mailboxes
    assert change_mail(client, team.people.member, team, BLOG_MAIL) == [404] * 5
    assert f"new@{BLOG_MAIL}" not in team.mailcow.mailboxes


def test_a_member_with_everything_changes_mail_only_with_the_tick(client, team):
    member = team.people.member
    assert change_mail(client, member, team, BLOG_MAIL) == [403] * 5

    async def tick():
        async with session_scope() as session:
            await session.execute(update(AdminUser).where(AdminUser.email == MEMBER).values(looks_after_mail=True))

    asyncio.run(tick())
    assert change_mail(client, member, team, BLOG_MAIL) == [200] * 5
    # Mailboxes and forwarding, not which domains there are.
    for method, path in (("DELETE", f"/mail/domains/{BLOG_MAIL}"), ("POST", "/mail/domains")):
        answer = client.request(method, API + path, headers=member, json={"domain": "more.example"})
        assert (answer.status_code, answer.json()["detail"]) == (403, "Only owners and admins can change this.")


def test_an_open_log_ends_when_the_project_is_taken_away(client, team, monkeypatch):
    """It asks again while it is open. Here it asks every time, and the project goes before the second."""
    give(look=["shop"])
    deployment = team.shop["deploymentId"]
    asyncio.run(_still(deployment))
    monkeypatch.setattr(log_stream, "ASK_AGAIN_SECONDS", 0)
    asked_at = []
    really = log_stream.still_may_follow

    async def then_taken_away(session, person_id, deployment_id):
        asked_at.append(await really(session, person_id, deployment_id))
        if len(asked_at) == 1:
            await asyncio.to_thread(give)
        return asked_at[-1]

    monkeypatch.setattr(log_stream, "still_may_follow", then_taken_away)
    answer = client.get(f"{API}/deploys/{deployment}/logs/stream", headers=team.people.member)
    assert asked_at == [True, False]
    assert answer.text.rstrip().endswith('data: {"message": "Deployment not found."}')


def test_mail_of_a_project_doesnt_tell_what_the_account_uses(client, team):
    give(mail=["shop"])
    its = client.get(f"{API}/mail/domains/{SHOP_MAIL}", headers=team.people.member)
    assert its.status_code == 200 and its.json()["usage"] is None
    assert client.get(f"{API}/mail/domains/{SHOP_MAIL}", headers=team.people.owner).json()["usage"]["mailboxes_used"] > 0


def test_the_menu_has_only_what_works(client):
    people = seed_people(client)
    give()
    seen = client.get(f"{API}/meta/capabilities", headers=people.member).json()
    assert seen["person"]["reach"] == "chosen"
    ids = {place: [i["id"] for i in items] for place, items in seen["items"].items() if items}
    assert ids == {
        "menu": ["core.projects"],
        "project_tabs": ["core.overview", "analytics.analytics", "mail.mail"],
        "overview_services": ["mail.mail"],
        "overview_cards": ["analytics.visitors", "uptime.uptime", "core.logs"],
        "app_tabs": ["core.overview", "core.deployments", "core.logs", "domains.domains", "core.variables"],
        "app_cards": ["errors.errors"],
        "use_cards": ["usage.usage"],
        "account_sections": ["core.profile", "mcp.ai-apps"],
    }
    owner = client.get(f"{API}/meta/capabilities", headers=people.owner).json()
    assert owner["person"]["reach"] == "all" and len(json.dumps(owner["items"])) > len(json.dumps(seen["items"]))


def test_with_no_project_the_list_is_empty(client, team):
    give()
    answer = client.get(f"{API}/console/projects", headers=team.people.member)
    assert (answer.status_code, answer.json()) == (200, [])
