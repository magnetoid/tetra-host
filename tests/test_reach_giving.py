"""An owner chooses what a member can reach: on the Team page, in an invitation, and for new people
who sign in with the team's own provider."""

import asyncio
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select

import app.modules.sso.service as sso_module
from app.db import session_scope
from app.models import (
    AdminUser,
    DeployHook,
    Domain,
    NotificationChannel,
    ProjectAccess,
    TenantInvite,
    TenantResource,
    WorkspaceProject,
)
from tests.deploy_fakes import host  # noqa: F401
from tests.mail_fakes import cloudflare, mailcow  # noqa: F401
from tests.plugin_people import team_id
from tests.reach_people import MEMBER, SHOP_MAIL, two_projects
from tests.test_audit_sign_in import events
from tests.test_console_projects import shop  # noqa: F401
from tests.test_plugin_guards import API
from tests.test_sso_api import REDIRECT_URI, _configure_sso, _fake_idp
from tests.two import at_once

LOOK = {"everything": False, "projects": [{"project": "shop", "look": True}]}
MAIL = {"everything": False, "projects": [{"project": "shop", "mail": True}]}
BOTH = {"everything": False, "projects": [{"project": "shop", "look": True, "mail": True}]}
EVERYTHING = {"everything": True}
NEW_PASSWORD = "a-long-password-1"


@pytest.fixture
def team(client, shop, mailcow, cloudflare):  # noqa: F811
    return two_projects(client, shop, mailcow)


def person(client, headers, email: str = MEMBER) -> dict:
    members = client.get(f"{API}/team", headers=headers).json()["members"]
    return next(m for m in members if m["email"] == email)


def set_reach(client, team, reach: dict, *, by=None, email: str = MEMBER):
    wanted = person(client, team.people.owner, email)["id"]
    return client.put(f"{API}/team/members/{wanted}/reach", headers=by or team.people.owner, json=reach)


def projects_of(client, headers) -> list[str]:
    return [p["slug"] for p in client.get(f"{API}/console/projects", headers=headers).json()]


def run(work):
    async def go():
        async with session_scope() as session:
            return await work(session)

    return asyncio.run(go())


def test_an_owner_gives_a_project(client, team):
    answer = set_reach(client, team, BOTH)
    assert answer.status_code == 200, answer.text
    given = {"everything": False, "looks_after_mail": False,
             "projects": [{"project": "shop", "name": "Shop", "look": True, "mail": True}]}
    assert answer.json()["member"]["reach"] == given
    assert person(client, team.people.owner)["reach"] == given
    assert projects_of(client, team.people.member) == ["shop"]
    assert events("team.reach") == [("owner@acme.example", "team.reach", MEMBER, "Shop: look, mail")]
    assert set_reach(client, team, EVERYTHING).json()["member"]["reach"]["everything"] is True
    assert projects_of(client, team.people.member) == ["blog", "shop"]


def test_only_an_owner_gives_it(client, team):
    for headers in (team.people.admin, team.people.member):
        assert set_reach(client, team, LOOK, by=headers).status_code == 403
    assert set_reach(client, team, LOOK, by=team.people.other).status_code == 404
    # And only they are told who has what.
    assert person(client, team.people.admin)["reach"] is None


@pytest.mark.parametrize("email", ["owner@acme.example", "admin@acme.example"])
def test_only_members_are_limited(client, team, email):
    answer = set_reach(client, team, LOOK, email=email)
    assert (answer.status_code, answer.json()["detail"]) == (409, "Admins and owners reach everything.")


def test_made_an_admin_they_reach_everything_again(client, team):
    member = set_reach(client, team, LOOK).json()["member"]
    for role in ("admin", "member"):
        answer = client.post(f"{API}/team/members/{member['id']}/role", headers=team.people.owner, json={"role": role})
        assert answer.json()["reach"]["everything"] is True, role
    assert run(lambda s: s.scalar(select(ProjectAccess.id))) is None


def test_mail_needs_a_domain_that_is_in_the_project(client, team):
    made = client.post(f"{API}/teams/acme/projects", headers=team.people.owner, json={"name": "Empty"})
    assert made.status_code < 300, made.text
    answer = set_reach(client, team, {"everything": False, "projects": [{"project": "empty", "mail": True}]})
    assert (answer.status_code, answer.json()["detail"]) == (409, "Put the mail domain into the project first.")
    assert person(client, team.people.owner)["reach"]["everything"] is True


def test_mail_on_an_address_of_the_project_is_written_down_when_given(client, team):
    """The Mail tab shows it in the project by itself, so an owner can give it. From then on it is fixed:
    another address of the app later on doesn't change who reaches which mail."""

    async def by_itself(session):
        mail = await session.scalar(select(TenantResource).where(TenantResource.external_id == SHOP_MAIL))
        mail.project_id = None
        session.add(Domain(
            tenant_id=mail.tenant_id, project=team.shop["app"], hostname=f"www.{SHOP_MAIL}", status="verified",
        ))

    run(by_itself)
    offered = client.get(f"{API}/team", headers=team.people.owner).json()["projects"]
    assert offered == [{"project": "blog", "name": "Blog", "mail": ["blog.example"]}, {"project": "shop", "name": "Shop", "mail": [SHOP_MAIL]}]
    assert set_reach(client, team, MAIL).status_code == 200
    its = client.get(f"{API}/console/projects/shop/mail", headers=team.people.member).json()
    assert [d["name"] for d in its["domains"]] == [SHOP_MAIL]
    assert events("mail.project_add") == [("owner@acme.example", "mail.project_add", f"{asyncio.run(team_id('acme'))}/shop", SHOP_MAIL)]


def test_mail_that_may_belong_to_two_projects_is_nobodys(client, team):
    """One project is on the address above it and another on one below: an owner has to say whose it is."""

    async def between(session):
        mine = await team_id("acme")
        for project, name in ((team.shop["app"], "wide.example"), (team.blog["app"], "app.part.wide.example")):
            session.add(Domain(tenant_id=mine, project=project, hostname=name, status="verified"))
        session.add(TenantResource(
            tenant_id=mine, provider="mailcow", resource_type="mail_domain", external_id="part.wide.example",
        ))

    run(between)
    offered = client.get(f"{API}/team", headers=team.people.owner).json()["projects"]
    assert [p["mail"] for p in offered] == [["blog.example"], [SHOP_MAIL]]


def test_what_can_be_given_is_told_only_to_owners(client, team):
    client.post(f"{API}/teams/acme/projects", headers=team.people.owner, json={"name": "Empty"})
    offered = client.get(f"{API}/team", headers=team.people.owner).json()["projects"]
    assert {p["project"]: p["mail"] for p in offered} == {"blog": ["blog.example"], "shop": [SHOP_MAIL], "empty": []}
    for headers in (team.people.admin, team.people.member):
        assert client.get(f"{API}/team", headers=headers).json()["projects"] == []


def test_a_project_that_isnt_theirs_cant_be_given(client, team):
    answer = set_reach(client, team, {"everything": False, "projects": [{"project": "elsewhere", "look": True}]})
    assert (answer.status_code, answer.json()["detail"]) == (404, "Project not found.")


def test_mail_of_the_whole_account_is_a_tick(client, team):
    answer = set_reach(client, team, {"everything": True, "looks_after_mail": True})
    assert answer.json()["member"]["reach"]["looks_after_mail"] is True
    assert client.get(f"{API}/meta/capabilities", headers=team.people.member).json()["person"]["looks_after_mail"]
    # It goes with everything: who is limited has mail by project.
    assert set_reach(client, team, LOOK | {"looks_after_mail": True}).json()["member"]["reach"]["looks_after_mail"] is False


def invite(client, team, reach: dict | None, email: str = "new@acme.example", role: str = "member"):
    body = {"email": email, "role": role} | ({"reach": reach} if reach else {})
    return client.post(f"{API}/team/invites", headers=team.people.owner, json=body)


def join(client, made) -> dict[str, str]:
    joined = client.post(
        f"{API}/auth/accept-invite", json={"token": made.json()["token"], "full_name": "New", "password": NEW_PASSWORD}
    )
    assert joined.status_code == 200, joined.text
    return {"Authorization": f"Bearer {joined.json()['token']}"}


def test_an_invitation_carries_it_and_leaves_out_deleted_projects(client, team):
    reach = {"everything": False, "projects": [{"project": "shop", "look": True}, {"project": "blog", "look": True}]}
    made = invite(client, team, reach)
    assert [p["project"] for p in made.json()["invite"]["reach"]["projects"]] == ["blog", "shop"]

    async def gone(session):
        blog = await session.scalar(select(WorkspaceProject).where(WorkspaceProject.slug == "blog"))
        blog.tenant_id = await team_id("other")  # As good as deleted for this team.

    run(gone)
    headers = join(client, made)
    assert projects_of(client, headers) == ["shop"]
    assert client.get(f"{API}/apps", headers=headers).status_code == 403


def test_an_invitation_without_it_gives_everything(client, team):
    assert projects_of(client, join(client, invite(client, team, None))) == ["blog", "shop"]
    answer = invite(client, team, LOOK, email="boss@acme.example", role="admin")
    assert (answer.status_code, answer.json()["detail"]) == (409, "Admins and owners reach everything.")


def test_who_comes_back_has_what_the_new_invitation_says(client, team):
    member = set_reach(client, team, LOOK).json()["member"]
    removed = client.delete(f"{API}/team/members/{member['id']}", headers=team.people.owner)
    assert removed.status_code == 200
    blog = {"everything": False, "projects": [{"project": "blog", "look": True}]}
    assert projects_of(client, join(client, invite(client, team, blog, email=MEMBER))) == ["blog"]
    client.delete(f"{API}/team/members/{member['id']}", headers=team.people.owner)
    assert projects_of(client, join(client, invite(client, team, None, email=MEMBER))) == ["blog", "shop"]


def provider(client, team, **more) -> None:
    _configure_sso(client, team.people.owner, allowed_domains="acme.example", **more)


def by_provider(client, team, monkeypatch, email: str) -> dict[str, str]:
    monkeypatch.setattr(sso_module, "request_json", _fake_idp(email=email))
    sso_module._discovery_cache.clear()
    url = client.get(f"{API}/auth/sso/acme/authorize", params={"redirect_uri": REDIRECT_URI}).json()["authorize_url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    answer = client.post(f"{API}/auth/sso/callback", json={"code": "c", "state": state, "redirect_uri": REDIRECT_URI})
    assert answer.status_code == 200, answer.text
    return {"Authorization": f"Bearer {answer.json()['token']}"}


def test_single_sign_on_gives_nothing_to_new_people_unless_told(client, team, monkeypatch):
    provider(client, team)
    assert client.get(f"{API}/sso", headers=team.people.owner).json()["new_people_reach"] == "chosen"
    assert projects_of(client, by_provider(client, team, monkeypatch, "one@acme.example")) == []
    provider(client, team, new_people_reach="all")
    assert projects_of(client, by_provider(client, team, monkeypatch, "two@acme.example")) == ["blog", "shop"]
    provider(client, team)  # One that doesn't know of it leaves it as it is.
    assert client.get(f"{API}/sso", headers=team.people.owner).json()["new_people_reach"] == "all"


@pytest.mark.parametrize("more", [{}, {"default_role": "admin"}])
def test_single_sign_on_isnt_a_way_around_a_limit(client, team, monkeypatch, more):
    """Somebody limited may have another address at the provider, or change theirs here, and come as a new person."""
    provider(client, team, new_people_reach="all", **more)
    set_reach(client, team, LOOK)
    headers = by_provider(client, team, monkeypatch, "same-person@acme.example")
    assert projects_of(client, headers) == []
    assert person(client, team.people.owner, "same-person@acme.example")["role"] == "member"


def test_an_invitation_counts_also_through_single_sign_on(client, team, monkeypatch):
    provider(client, team, new_people_reach="all")
    made = invite(client, team, LOOK)
    assert projects_of(client, by_provider(client, team, monkeypatch, "new@acme.example")) == ["shop"]
    # It is used up.
    assert client.get(f"{API}/auth/invite", params={"token": made.json()["token"]}).status_code == 404
    assert run(lambda s: s.scalar(select(TenantInvite.status))) == "accepted"


def test_limiting_somebody_switches_off_their_hooks(client, team):
    """What they set up goes on deploying otherwise, and they know its secret."""

    async def hooks(session):
        mine = await team_id("acme")
        ids = dict((await session.execute(select(AdminUser.email, AdminUser.id))).all())
        for project, by in (("theirs", ids[MEMBER]), ("owners", ids["owner@acme.example"]), ("unknown", None)):
            session.add(DeployHook(tenant_id=mine, project=project, created_by=by))

    run(hooks)
    answer = set_reach(client, team, LOOK).json()
    assert (answer["pushes_off"], answer["pushes_unknown"]) == (["theirs"], ["unknown"])
    left = run(lambda s: s.scalars(select(DeployHook.project).where(DeployHook.enabled.is_(True)).order_by(DeployHook.project)))
    assert left.all() == ["owners", "unknown"]
    again = set_reach(client, team, EVERYTHING).json()
    assert (again["pushes_off"], again["pushes_unknown"]) == ([], [])


def test_who_comes_back_limited_doesnt_deploy_by_an_old_hook(client, team):
    member = person(client, team.people.owner)["id"]

    async def hook(session):
        session.add(DeployHook(tenant_id=await team_id("acme"), project="theirs", created_by=member))

    run(hook)
    client.delete(f"{API}/team/members/{member}", headers=team.people.owner)
    join(client, invite(client, team, LOOK, email=MEMBER))
    assert run(lambda s: s.scalar(select(DeployHook.enabled))) is False


def test_limiting_somebody_stops_the_notices_they_set_up(client, team):
    """Those tell of every project of the account."""
    for headers, name in ((team.people.member, "Theirs"), (team.people.owner, "Owner's")):
        made = client.post(f"{API}/account/notifications", headers=headers, json={"name": name, "url": "https://hook.example/x"})
        assert made.status_code == 201, made.text

    async def from_before(session):
        session.add(NotificationChannel(tenant_id=await team_id("acme"), name="", url="https://old.example/secret"))

    run(from_before)
    answer = set_reach(client, team, LOOK).json()
    # Without a name it is told by its host: the rest of an address is often a key.
    assert (answer["notices_off"], answer["notices_unknown"]) == (["Theirs"], ["old.example"])
    left = run(lambda s: s.scalars(select(NotificationChannel.name).where(NotificationChannel.enabled.is_(True))))
    assert sorted(left.all()) == ["", "Owner's"]


def test_two_owners_change_it_at_once(client, team):
    from app.modules.team.reach import ReachIn, TeamReach

    member = person(client, team.people.owner)["id"]

    def give(reach):
        async def work(session):
            await TeamReach(session, await team_id("acme")).give(member, ReachIn(**reach))

        return work

    blog = {"everything": False, "projects": [{"project": "blog", "look": True}]}
    asyncio.run(at_once(give(BOTH), give(blog)))
    assert projects_of(client, team.people.member) in (["shop"], ["blog"])
