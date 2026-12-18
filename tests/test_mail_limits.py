"""A plan says how many mailboxes a team may have and how much mail storage in all. Storage
counts what is given to each mailbox, so a team can't overrun its share later."""

import asyncio

from app.db import session_scope
from app.models import Plan, Tenant, TenantResource
from app.models.tenant_resource import (
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_MAIL_DOMAIN,
    RESOURCE_TYPE_MAILBOX,
)
from tests.mail_fakes import mailcow  # noqa: F401 (a fixture)
from tests.plugin_people import seed_people, team_id

API = "/api/v1"


async def _plan(slug: str, *, mailboxes: int, storage_mb: int, platform: bool = False) -> None:
    async with session_scope() as session:
        plan = Plan(key=f"mail-{slug}", name="Mail", max_apps=1, max_mailboxes=mailboxes, mail_storage_mb=storage_mb)
        session.add(plan)
        await session.flush()
        team = await session.get(Tenant, await team_id(slug))
        team.plan_id = plan.id
        team.is_platform_scope = platform


def _team_with(client, fake, *, mailboxes: dict[str, int], limit: int, storage_mb: int, platform: bool = False):
    """Acme with acme.example and these mailboxes (address: quota in MB), on a plan with these limits."""
    people = seed_people(client)
    fake.add_domain("acme.example")
    for address, quota in mailboxes.items():
        fake.add_mailbox(address, quota_mb=quota)

    async def own() -> None:
        team = await team_id("acme")
        async with session_scope() as session:
            session.add(TenantResource(tenant_id=team, provider=PROVIDER_MAILCOW, resource_type=RESOURCE_TYPE_MAIL_DOMAIN, external_id="acme.example", display_name="acme.example"))
            session.add_all(
                TenantResource(tenant_id=team, provider=PROVIDER_MAILCOW, resource_type=RESOURCE_TYPE_MAILBOX, external_id=a, display_name=a)
                for a in mailboxes
            )

    asyncio.run(own())
    asyncio.run(_plan("acme", mailboxes=limit, storage_mb=storage_mb, platform=platform))
    return people


def _add(client, people, local: str, quota_mb: int):
    return client.post(
        f"{API}/mail/mailboxes", headers=people.owner,
        json={"local_part": local, "domain": "acme.example", "password": "a-long-password-1", "quota_mb": quota_mb},
    )


def test_count_limit(client, mailcow):  # noqa: F811
    people = _team_with(client, mailcow, mailboxes={"a@acme.example": 100, "b@acme.example": 100}, limit=2, storage_mb=10240)
    answer = _add(client, people, "c", 100)
    assert answer.status_code == 402
    assert answer.json()["detail"] == "Your plan allows 2 mailboxes and you have 2. Remove one, or ask for a larger plan."
    assert "c@acme.example" not in mailcow.mailboxes


def test_storage_limit(client, mailcow):  # noqa: F811
    people = _team_with(client, mailcow, mailboxes={"a@acme.example": 1536}, limit=10, storage_mb=2048)
    answer = _add(client, people, "c", 1024)
    assert answer.status_code == 402
    assert answer.json()["detail"] == (
        "Your plan allows 2 GB of mail and 1.5 GB is given to mailboxes. Choose a smaller size, or ask for a larger plan."
    )
    assert _add(client, people, "c", 512).status_code == 200


def test_raising_a_quota_is_checked(client, mailcow):  # noqa: F811
    people = _team_with(client, mailcow, mailboxes={"a@acme.example": 1024, "b@acme.example": 512}, limit=10, storage_mb=2048)
    answer = client.patch(f"{API}/mail/mailboxes/a@acme.example", headers=people.owner, json={"quota_mb": 2048})
    assert answer.status_code == 402
    assert mailcow.mailboxes["a@acme.example"]["quota_mb"] == 1024
    assert client.patch(f"{API}/mail/mailboxes/a@acme.example", headers=people.owner, json={"quota_mb": 1536}).status_code == 200


def test_lowering_is_always_allowed(client, mailcow):  # noqa: F811
    people = _team_with(client, mailcow, mailboxes={"a@acme.example": 4096}, limit=1, storage_mb=1024)
    answer = client.patch(f"{API}/mail/mailboxes/a@acme.example", headers=people.owner, json={"quota_mb": 2048})
    assert answer.status_code == 200, answer.text


def test_over_the_limit_keeps_what_it_has(client, mailcow):  # noqa: F811
    people = _team_with(client, mailcow, mailboxes={"a@acme.example": 2048, "b@acme.example": 2048}, limit=1, storage_mb=1024)
    listed = client.get(f"{API}/mail", headers=people.member).json()
    assert [m["username"] for m in listed["mailboxes"]] == ["a@acme.example", "b@acme.example"]
    assert client.patch(f"{API}/mail/mailboxes/a@acme.example", headers=people.owner, json={"name": "Ann"}).status_code == 200
    assert client.delete(f"{API}/mail/mailboxes/b@acme.example", headers=people.owner).status_code == 200


def test_platform_team_is_never_refused(client, mailcow):  # noqa: F811
    people = _team_with(client, mailcow, mailboxes={"a@acme.example": 4096}, limit=0, storage_mb=0, platform=True)
    assert _add(client, people, "c", 4096).status_code == 200


def test_usage_reports_mail(client, mailcow):  # noqa: F811
    people = _team_with(client, mailcow, mailboxes={"a@acme.example": 1024, "b@acme.example": 512}, limit=25, storage_mb=25600)
    usage = client.get(f"{API}/usage", headers=people.member).json()
    assert (usage["mailboxes_used"], usage["mailboxes_limit"]) == (2, 25)
    assert (usage["mail_storage_mb_used"], usage["mail_storage_mb_limit"]) == (1536, 25600)
    mail = client.get(f"{API}/mail/usage", headers=people.member).json()
    assert mail == {"mailboxes_used": 2, "mailboxes_limit": 25, "storage_mb_used": 1536, "storage_mb_limit": 25600, "unlimited": False}


def test_a_new_mail_domain_has_room_for_the_plan(client, mailcow):  # noqa: F811
    """Mailcow's own caps on a domain must not stop a team before its plan does."""
    from tests.test_mail_domains import _give

    people = seed_people(client)
    asyncio.run(_give("acme", address="acme.example"))
    asyncio.run(_plan("acme", mailboxes=25, storage_mb=25600))
    assert client.post(f"{API}/mail/domains", headers=people.owner, json={"domain": "acme.example"}).status_code == 200
    (_, _, kwargs), = [c for c in mailcow.calls if c[0] == "create_domain"]
    assert (kwargs["quota_mb"], kwargs["max_mailboxes"]) == (25600, 25)


def test_size_zero_or_less_is_refused(client, mailcow):  # noqa: F811
    """On Mailcow a mailbox of size 0 has no limit, which would get around the plan."""
    people = _team_with(client, mailcow, mailboxes={"a@acme.example": 2048}, limit=10, storage_mb=2048)
    for size in (0, -500):
        assert _add(client, people, "c", size).status_code == 422
    assert "c@acme.example" not in mailcow.mailboxes


def test_mailcow_caps_follow_the_plan(client, mailcow):  # noqa: F811
    """A domain made on a smaller plan still had that plan's caps in Mailcow."""
    people = _team_with(client, mailcow, mailboxes={"a@acme.example": 1024}, limit=200, storage_mb=204800)
    assert _add(client, people, "c", 1024).status_code == 200
    assert mailcow.caps["acme.example"] == {"mailboxes": 200, "quota_mb": 204800}
    names = [name for name, _, _ in mailcow.calls]
    assert names.index("set_domain_caps") < names.index("create_mailbox")


def test_two_at_once_cant_both_pass(client, mailcow):  # noqa: F811
    from concurrent.futures import ThreadPoolExecutor

    people = _team_with(client, mailcow, mailboxes={"a@acme.example": 100}, limit=2, storage_mb=10240)
    mailcow.delay = 0.05
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda local: _add(client, people, local, 100), ["b", "c"]))
    assert sorted(a.status_code for a in answers) == [200, 402]
    assert len(mailcow.mailboxes) == 2
