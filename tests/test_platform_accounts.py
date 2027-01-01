"""`/api/v1/admin/accounts`: every account on the platform, for platform admins."""

import asyncio
import logging
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import event, select

from app.config import get_settings
from app.db import session_scope
from app.db.session import get_engine
from app.models import AdminUser, Deployment, Plan, Tenant, TenantResource, WorkspaceProject
from app.models.audit import AuditEvent
from app.models.tenant_resource import (
    PROVIDER_CLOUDFLARE,
    PROVIDER_DOCKER,
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_APP,
    RESOURCE_TYPE_DNS_ZONE,
    RESOURCE_TYPE_MAIL_DOMAIN,
)
from app.modules.auth.service import AuthService
from app.modules.team.service import TeamError
from app.services.docker_engine import DockerEngineError
from tests.mail_fakes import mailcow  # noqa: F401
from tests.plugin_people import PASSWORD, sign_in

API = "/api/v1/admin/accounts"
NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)
SIZES = {"cpu_millicores": 8000, "mem_mb": 8192, "disk_mb": 10240}


async def _seed() -> dict[str, str]:
    async with session_scope() as session:
        password = AuthService(session).hash_password(PASSWORD)
        plan = Plan(key="studio-plan", name="Studio", max_apps=5, max_domains=10, max_mailboxes=20, **SIZES)
        session.add_all([
            plan, Plan(key="old", name="Old", max_apps=1, max_domains=1, is_archived=True, **SIZES),
        ])
        await session.flush()
        harbor = Tenant(name="Harbor", slug="harbor", status="active", plan_id=plan.id)
        studio = Tenant(name="Studio", slug="studio", status="pending")
        refused = Tenant(name="Refused", slug="refused", status="rejected")
        session.add_all([harbor, studio, refused])
        await session.flush()

        def person(who: str, role: str, days: int, **more) -> AdminUser:
            return AdminUser(
                tenant_id=harbor.id, email=f"{who}@harbor.example", full_name=who.title(), role=role,
                password_hash=password, last_login_at=NOW - timedelta(days=days), **more,
            )

        people = [
            person("ana", "owner", 5), person("max", "member", 3),
            person("gone", "owner", 1, is_active=False),
        ]
        session.add_all(people)
        for name in ("Shop", "Website"):
            session.add(WorkspaceProject(tenant_id=harbor.id, slug=name.lower(), name=name))
        for provider, kind, name in (
            (PROVIDER_DOCKER, RESOURCE_TYPE_APP, "harbor-shop"),
            (PROVIDER_CLOUDFLARE, RESOURCE_TYPE_DNS_ZONE, "zone-1"),
            (PROVIDER_MAILCOW, RESOURCE_TYPE_MAIL_DOMAIN, "harbor.example"),
        ):
            session.add(TenantResource(
                tenant_id=harbor.id, provider=provider, resource_type=kind,
                external_id=name, display_name=name,
            ))
        session.add(Deployment(
            tenant_id=harbor.id, project="harbor-shop", status="ready", domain="shop.harbor.example",
        ))
        await session.flush()
        return {p.full_name: p.id for p in people}


async def _second_step(person_id: str) -> None:
    async with session_scope() as session:
        (await session.get(AdminUser, person_id)).totp_enabled = True


@pytest.fixture
def world(client) -> SimpleNamespace:
    ids = asyncio.run(_seed())
    signed_in = SimpleNamespace(
        ids=ids,
        platform=sign_in(
            client, os.environ["ADMIN_BOOTSTRAP_EMAIL"], os.environ["ADMIN_BOOTSTRAP_PASSWORD"]
        ),
        owner=sign_in(client, "ana@harbor.example"),
        member=sign_in(client, "max@harbor.example"),
    )
    # After signing in, which would ask for a code.
    asyncio.run(_second_step(ids["Ana"]))
    return signed_in


@pytest.fixture
def docker(monkeypatch):
    """Says that the shop is running, or nothing when ``down``."""
    state = SimpleNamespace(down=False)

    async def stacks(self, *args, **kwargs):
        if state.down:
            raise DockerEngineError(message="Docker is not there.", code=503)
        return [{"Name": "harbor-shop", "Status": "running(1)"}]

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.list_stacks", stacks)
    return state


def make(client, headers, name="Blue Door", email="ida@blue.example", **more):
    return client.post(API, headers=headers, json={"name": name, "owner_email": email, **more})


def slugs(client, headers, **params) -> list[str]:
    return [a["slug"] for a in client.get(API, headers=headers, params=params).json()]


def token_of(link: dict) -> str:
    return link["accept_url"].split("token=")[1]


def test_only_platform_admins(client, world):
    role = {"role": "owner"}
    for headers in (world.owner, world.member):
        for slug in ("harbor", "no-such"):
            for method, path, body in (
                ("GET", "", None), ("POST", "", {"name": "X", "owner_email": "x@x.example"}),
                ("GET", f"/{slug}", None), ("POST", f"/{slug}/owner-link", {"email": "x@x.example"}),
                ("POST", f"/{slug}/people/{world.ids['Max']}/role", role),
            ):
                answer = client.request(method, API + path, headers=headers, json=body)
                assert (answer.status_code, answer.json()["detail"]) == (403, "Platform admin only.")


def test_the_list(client, world):
    answer = client.get(API, headers=world.platform)
    assert answer.status_code == 200, answer.text
    rows = answer.json()
    names = [a["name"] for a in rows]
    assert names[0] == "Studio"
    assert names[1:] == sorted(names[1:], key=str.lower)
    harbor = next(a for a in rows if a["slug"] == "harbor")
    assert harbor["owners"] == [{"name": "Ana", "email": "ana@harbor.example"}]
    assert (harbor["people"], harbor["projects"], harbor["plan_key"]) == (2, 2, "studio-plan")
    # Signing in for this test was the latest.
    assert harbor["last_sign_in"] > NOW.isoformat()[:10]
    studio = rows[0]
    assert (studio["owners"], studio["people"], studio["last_sign_in"]) == ([], 0, None)
    assert [a["slug"] for a in rows if a["is_platform"]] == [
        s for s in slugs(client, world.platform) if s not in ("studio", "harbor", "refused")
    ]
    assert slugs(client, world.platform, limit=1, offset=1) == [rows[1]["slug"]]


def test_the_list_asks_the_same_number_of_questions_for_any_number_of_accounts(client, world):
    asked = []

    def count(conn, cursor, statement, *_):
        asked.append(statement)

    def questions() -> int:
        asked.clear()
        assert client.get(API, headers=world.platform).status_code == 200
        return len(asked)

    async def more() -> None:
        async with session_scope() as session:
            session.add_all(Tenant(name=f"A{i}", slug=f"a-{i}", status="active") for i in range(10))

    event.listen(get_engine().sync_engine, "before_cursor_execute", count)
    try:
        before = questions()
        asyncio.run(more())
        assert questions() == before
    finally:
        event.remove(get_engine().sync_engine, "before_cursor_execute", count)


def test_one_account(client, world, docker, mailcow):  # noqa: F811
    mailcow.add_domain("harbor.example")
    mailcow.add_mailbox("ana@harbor.example")
    mailcow.add_mailbox("somebody@else.example")
    client.post("/api/v1/team/invites", headers=world.owner, json={"email": "new@harbor.example"})
    answer = client.get(f"{API}/harbor", headers=world.platform)
    assert answer.status_code == 200, answer.text
    account = answer.json()
    assert [(p["name"], p["role"], p["second_step"]) for p in account["team"]] == [
        ("Ana", "owner", True), ("Max", "member", False),
    ]
    assert [(i["email"], i["role"]) for i in account["invites"]] == [("new@harbor.example", "member")]
    assert account["plan_name"] == "Studio"
    assert account["use"] == {
        "apps": 1, "apps_limit": 5, "domains": 1, "domains_limit": 10, "mailboxes": 1, "mailboxes_limit": 20,
    }
    projects = {p["name"]: p for p in account["project_list"]}
    assert {"Shop", "Website"} <= projects.keys()
    # The app belongs to no project yet, so asking for the page gave it one.
    assert "live" in [p["state"] for p in projects.values()]
    assert client.get(f"{API}/no-such", headers=world.platform).status_code == 404


def test_the_page_opens_without_docker_and_mail(client, world, docker, mailcow):  # noqa: F811
    docker.down = mailcow.silent = True
    answer = client.get(f"{API}/harbor", headers=world.platform)
    assert answer.status_code == 200, answer.text
    account = answer.json()
    assert account["use"]["mailboxes"] is None
    assert "unknown" in [p["state"] for p in account["project_list"]]


def test_the_page_waits_only_a_moment_for_the_mail_server(client, world, docker, mailcow, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.modules.platform_accounts.service.MAIL_SECONDS", 0.05)
    mailcow.delay = 2
    account = client.get(f"{API}/harbor", headers=world.platform).json()
    assert account["use"]["mailboxes"] is None


def test_a_plan_without_a_limit_for_domains(client, world, docker, mailcow):  # noqa: F811
    async def no_limit():
        async with session_scope() as session:
            (await session.scalar(select(Plan).where(Plan.key == "studio-plan"))).max_domains = 0

    asyncio.run(no_limit())
    use = client.get(f"{API}/harbor", headers=world.platform).json()["use"]
    assert (use["domains_limit"], use["mailboxes_limit"]) == (None, 20)


def test_the_panels_own_account_has_no_limits(client, world, docker, mailcow):  # noqa: F811
    own = next(a for a in client.get(API, headers=world.platform).json() if a["is_platform"])
    use = client.get(f"{API}/{own['slug']}", headers=world.platform).json()["use"]
    assert (use["apps_limit"], use["domains_limit"], use["mailboxes_limit"]) == (None, None, None)


def test_a_new_account(client, world, docker, mailcow, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    made = make(client, world.platform, plan_key="studio-plan", email=" Ida@Blue.example ")
    assert made.status_code == 201, made.text
    account, link = made.json()["account"], made.json()["link"]
    assert (account["slug"], account["status"], account["plan_key"]) == ("blue-door", "active", "studio-plan")
    assert link["email"] == "ida@blue.example"
    token = token_of(link)
    assert token not in caplog.text

    seen = client.get(f"{API}/blue-door", headers=world.platform)
    assert token not in seen.text and token not in client.get(API, headers=world.platform).text
    assert [i["role"] for i in seen.json()["invites"]] == ["owner"]

    preview = client.get("/api/v1/auth/invite", params={"token": token}).json()
    assert preview == {"tenant_name": "Blue Door", "email": "ida@blue.example", "role": "owner"}
    accepted = client.post(
        "/api/v1/auth/accept-invite", json={"token": token, "full_name": "Ida", "password": PASSWORD}
    )
    assert accepted.status_code == 200, accepted.text
    ida = {"Authorization": f"Bearer {accepted.json()['token']}"}
    team = client.get("/api/v1/team", headers=ida).json()
    assert [(m["email"], m["role"]) for m in team["members"]] == [("ida@blue.example", "owner")]


@pytest.mark.parametrize("email", [
    "max@harbor.example", "gone@harbor.example", os.environ.get("ADMIN_BOOTSTRAP_EMAIL", "admin@example.com"),
])
def test_an_email_that_is_taken_leaves_no_account(client, world, email):
    before = slugs(client, world.platform)
    answer = make(client, world.platform, email=email)
    assert answer.status_code == 409
    assert answer.json()["detail"] == "That email already belongs to somebody in another account."
    assert slugs(client, world.platform) == before


def test_names_that_are_alike(client, world):
    def slug(name: str, email: str) -> str:
        answer = make(client, world.platform, name=name, email=email)
        assert answer.status_code == 201, answer.text
        return answer.json()["account"]["slug"]

    assert slug("Harbor Café", "a@a.example") == "harbor-cafe"
    assert slug("Harbor Café", "b@b.example") == "harbor-cafe-2"
    assert slug("Đorđe i Žika", "c@c.example") == "djordje-i-zika"
    assert slug("Море", "d@d.example") == "account"
    assert slug("Река", "e@e.example") == "account-2"


@pytest.mark.parametrize("body", [
    {"name": "  "}, {"name": "x" * 121}, {"plan_key": "no-such"}, {"plan_key": "old"}, {"email": "no-email"},
])
def test_what_makes_no_sense_leaves_no_account(client, world, body):
    before = slugs(client, world.platform)
    answer = make(client, world.platform, **body)
    assert answer.status_code == 422, answer.text
    assert isinstance(answer.json()["detail"], str)
    assert slugs(client, world.platform) == before


def test_without_a_plan_it_starts_on_the_usual_one(client, world):
    assert make(client, world.platform).json()["account"]["plan_key"] == "free"


def test_a_new_owner_link_ends_the_old_one(client, world):
    first = make(client, world.platform).json()["link"]
    again = client.post(
        f"{API}/blue-door/owner-link", headers=world.platform, json={"email": "ida@blue.example"}
    )
    assert again.status_code == 201, again.text

    def opens(link: dict) -> int:
        return client.get("/api/v1/auth/invite", params={"token": token_of(link)}).status_code

    assert (opens(first), opens(again.json())) == (404, 200)


@pytest.mark.parametrize(("slug", "email", "code", "said"), [
    ("harbor", "max@harbor.example", 409,
     "They are in this account already. Make them an owner in the list of people."),
    ("studio", "max@harbor.example", 409, "That email already belongs to somebody in another account."),
    ("refused", "new@refused.example", 422, "This account was rejected, so it can't get an owner."),
    ("no-such", "new@refused.example", 404, "There is no account here."),
])
def test_who_gets_no_owner_link(client, world, slug, email, code, said):
    answer = client.post(f"{API}/{slug}/owner-link", headers=world.platform, json={"email": email})
    assert (answer.status_code, answer.json()["detail"]) == (code, said)


def test_somebody_who_was_removed_comes_back_as_an_owner(client, world):
    link = client.post(
        f"{API}/harbor/owner-link", headers=world.platform, json={"email": "gone@harbor.example"}
    )
    assert link.status_code == 201, link.text
    back = client.post("/api/v1/auth/accept-invite", json={
        "token": token_of(link.json()), "full_name": "Back Again", "password": "a-new-password",
    })
    assert (back.status_code, back.json()["admin"]["role"]) == (200, "owner")


def test_an_owner_is_made_for_a_customer(client, world):
    def give(who: str, role: str, slug: str = "harbor"):
        return client.post(
            f"{API}/{slug}/people/{world.ids[who]}/role", headers=world.platform, json={"role": role}
        )

    last = give("Ana", "member")
    assert (last.status_code, last.json()["detail"]) == (400, "An account must keep at least one owner.")
    made = give("Max", "owner")
    assert (made.status_code, made.json()["role"]) == (200, "owner")
    assert give("Ana", "admin").json()["role"] == "admin"
    assert give("Max", "admin", slug="studio").status_code == 404
    assert give("Max", "platform_admin").status_code == 400


def test_the_account_sees_what_was_done(client, world):
    client.post(
        f"{API}/harbor/people/{world.ids['Max']}/role", headers=world.platform, json={"role": "owner"}
    )
    client.post(f"{API}/harbor/owner-link", headers=world.platform, json={"email": "eva@harbor.example"})
    events = client.get("/api/v1/console/activity", headers=world.owner).json()["events"]
    # Who of the platform it was isn't told.
    assert [(e["actor"], e["action"], e["target"], e["details"]) for e in events[:2]] == [
        ("Platform staff", "team.invite", "eva@harbor.example", "owner"),
        ("Platform staff", "team.role", "max@harbor.example", "owner"),
    ]


def test_making_an_account_is_recorded_in_it(client, world):
    make(client, world.platform)

    async def recorded() -> list[tuple[str, str]]:


        async with session_scope() as session:
            account = await session.scalar(select(Tenant.id).where(Tenant.slug == "blue-door"))
            rows = await session.scalars(
                select(AuditEvent).where(AuditEvent.tenant_id == account).order_by(AuditEvent.action)
            )
            return [(e.action, e.target) for e in rows]

    assert asyncio.run(recorded()) == [
        ("account.create", "blue-door"), ("team.invite", "ida@blue.example"),
    ]


def test_the_panels_own_account_gets_no_owner(client, world, docker, mailcow):  # noqa: F811
    """An owner there would see what every account has, as platform admins do."""
    rows = client.get(API, headers=world.platform).json()
    own = next(a["slug"] for a in rows if a["is_platform"])
    refused = client.post(
        f"{API}/{own}/owner-link", headers=world.platform, json={"email": "new@panel.example"}
    )
    text = "This is the panel's own account, so it can't get an owner."
    assert (refused.status_code, refused.json()["detail"]) == (422, text)

    async def colleague() -> str:
        async with session_scope() as session:
            tenant = await session.scalar(select(Tenant).where(Tenant.slug == own))
            person = AdminUser(
                tenant_id=tenant.id, email="lea@panel.example", full_name="Lea", role="member",
                password_hash="x",
            )
            session.add(person)
            await session.flush()
            return person.id

    role = client.post(
        f"{API}/{own}/people/{asyncio.run(colleague())}/role", headers=world.platform, json={"role": "owner"}
    )
    assert (role.status_code, role.json()["detail"]) == (422, text)


def test_nothing_stays_of_an_account_whose_link_failed(client, world, monkeypatch):
    async def fails(*args, **kwargs):
        raise TeamError("No link today.")

    monkeypatch.setattr("app.modules.team.service.TeamService.create_invite", fails)
    assert make(client, world.platform).status_code == 400
    assert "blue-door" not in slugs(client, world.platform)


def test_an_account_cannot_take_the_short_name_of_the_panel(client, world):
    """`default` is the panel's own account, also where that one has another short name."""

    async def rename():
        async with session_scope() as session:
            tenant = await session.scalar(select(Tenant).where(Tenant.slug == "default"))
            tenant.slug = "panel"

    asyncio.run(rename())
    assert make(client, world.platform, name="Default").json()["account"]["slug"] == "default-2"


def test_a_link_to_a_wrong_address_is_cancelled(client, world, docker, mailcow):  # noqa: F811
    wrong = make(client, world.platform, email="ida@blu.example").json()["link"]
    path = f"{API}/blue-door"
    invite = client.get(path, headers=world.platform).json()["invites"][0]
    for headers in (world.owner, world.member):
        assert client.delete(f"{path}/invites/{invite['id']}", headers=headers).status_code == 403
    # Of another account.
    assert client.delete(f"{API}/harbor/invites/{invite['id']}", headers=world.platform).status_code == 404
    assert client.delete(f"{path}/invites/{invite['id']}", headers=world.platform).status_code == 200
    assert client.get(path, headers=world.platform).json()["invites"] == []
    joined = {"token": token_of(wrong), "full_name": "Ida", "password": PASSWORD}
    assert client.post("/api/v1/auth/accept-invite", json=joined).status_code == 404
    right = client.post(f"{path}/owner-link", headers=world.platform, json={"email": "ida@blue.example"})
    assert right.status_code == 201


def test_times_say_their_zone(client, world, docker, mailcow):  # noqa: F811
    client.post(f"{API}/studio/owner-link", headers=world.platform, json={"email": "new@studio.example"})
    studio = client.get(f"{API}/studio", headers=world.platform).json()
    harbor = client.get(f"{API}/harbor", headers=world.platform).json()
    listed = next(a for a in client.get(API, headers=world.platform).json() if a["slug"] == "harbor")
    for when in (
        studio["invites"][0]["expires_at"], harbor["last_sign_in"], listed["last_sign_in"],
        harbor["team"][0]["last_sign_in"],
    ):
        assert when.endswith(("Z", "+00:00")), when


@pytest.mark.parametrize("answer", [{"type": "error", "msg": "no"}, [None], "nonsense"])
def test_the_page_opens_when_the_mail_server_answers_nonsense(client, world, docker, monkeypatch, answer):
    settings = get_settings()
    monkeypatch.setattr(settings, "mailcow_url", "https://mail.example")
    monkeypatch.setattr(settings, "mailcow_api_key", "test-key")

    async def nonsense(*args, **kwargs):
        return answer

    monkeypatch.setattr("app.services.mailcow.request_json", nonsense)
    account = client.get(f"{API}/harbor", headers=world.platform)
    assert account.status_code == 200, account.text
    assert account.json()["use"]["mailboxes"] is None


def test_mailboxes_are_unknown_without_a_mail_server(client, world, docker):
    assert client.get(f"{API}/harbor", headers=world.platform).json()["use"]["mailboxes"] is None
