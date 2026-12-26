"""A mailbox's password is shown once, when the panel makes it, and never again: not in a
later answer, a list, an event or the log. A password someone typed is never sent back."""

import asyncio
import logging

from app.services.mailcow import MailcowAppPassword
from tests.mail_fakes import mailcow  # noqa: F401 (a fixture)
from tests.plugin_people import seed_people
from tests.test_mail_roles import _events, _own

API = "/api/v1/mail"
TYPED = "typed-Secret-Password-9"


def _acme(client, mailcow):  # noqa: F811
    people = seed_people(client)
    mailcow.add_domain("acme.example")
    asyncio.run(_own("acme", domains=("acme.example",)))
    return people


def _everything_readable(client, people) -> str:
    """Every answer a team member can read about mail, and the team's events."""
    texts = [client.get(f"{API}{path}", headers=people.owner).text for path in ("", "/aliases", "/domains/acme.example", "/usage")]
    texts.append(client.get(f"{API}/mailboxes/hi@acme.example/app-passwords", headers=people.owner).text)
    texts.append(repr(_events()))
    return "\n".join(texts)


def test_generated_password_is_returned_once(client, mailcow):  # noqa: F811
    people = _acme(client, mailcow)
    made = client.post(f"{API}/mailboxes", headers=people.owner, json={"local_part": "hi", "domain": "acme.example", "quota_mb": 256})
    assert made.status_code == 200, made.text
    password = made.json()["password"]
    assert len(password) >= 20 and made.json()["username"] == "hi@acme.example"
    assert mailcow.calls[-1][2]["password"] == password  # Mailcow got the same one
    assert password not in _everything_readable(client, people)

    reset = client.patch(f"{API}/mailboxes/hi@acme.example", headers=people.owner, json={"password": ""})
    assert reset.status_code == 200, reset.text
    new = reset.json()["password"]
    assert new and new != password
    assert new not in _everything_readable(client, people)


def test_typed_password_is_never_returned(client, mailcow):  # noqa: F811
    people = _acme(client, mailcow)
    made = client.post(f"{API}/mailboxes", headers=people.owner, json={"local_part": "hi", "domain": "acme.example", "password": TYPED, "quota_mb": 256})
    assert made.json()["password"] == ""
    changed = client.patch(f"{API}/mailboxes/hi@acme.example", headers=people.owner, json={"password": TYPED + "x"})
    assert changed.json()["password"] == ""
    assert TYPED not in made.text + changed.text
    short = client.patch(f"{API}/mailboxes/hi@acme.example", headers=people.owner, json={"password": "short"})
    assert short.status_code == 422


def test_no_password_in_log_or_events(client, mailcow, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    people = _acme(client, mailcow)
    made = client.post(f"{API}/mailboxes", headers=people.owner, json={"local_part": "hi", "domain": "acme.example", "quota_mb": 256})
    client.patch(f"{API}/mailboxes/hi@acme.example", headers=people.owner, json={"password": TYPED})
    app = client.post(f"{API}/mailboxes/hi@acme.example/app-passwords", headers=people.owner, json={"app_name": "phone"})
    for secret in (made.json()["password"], TYPED, app.json()["password"]):
        assert secret not in caplog.text
        assert secret not in repr(_events())


def test_app_password_only_in_its_create_answer(client, mailcow):  # noqa: F811
    people = _acme(client, mailcow)
    client.post(f"{API}/mailboxes", headers=people.owner, json={"local_part": "hi", "domain": "acme.example", "password": TYPED, "quota_mb": 256})
    app = client.post(f"{API}/mailboxes/hi@acme.example/app-passwords", headers=people.owner, json={"app_name": "phone"})
    assert app.status_code == 200, app.text
    secret = app.json()["password"]
    listed = client.get(f"{API}/mailboxes/hi@acme.example/app-passwords", headers=people.owner).json()
    assert [a["name"] for a in listed] == ["phone"]
    assert secret not in _everything_readable(client, people)


def test_short_typed_password_is_refused_without_echo(client, mailcow):  # noqa: F811
    people = _acme(client, mailcow)
    mailcow.add_mailbox("ann@acme.example")
    asyncio.run(_own("acme", mailboxes=("ann@acme.example",)))
    answer = client.patch(f"{API}/mailboxes/ann@acme.example", headers=people.owner, json={"password": "s3cr3t"})
    assert answer.status_code == 422
    assert answer.json() == {"detail": "Use at least 8 characters."}
    assert "s3cr3t" not in answer.text


def test_a_username_that_hides_another_teams_mailbox_is_404(client, mailcow):  # noqa: F811
    """The part after "@" is the team's own domain, but in an address of Mailcow's API the
    name would stop at "?" and mean the mailbox of somebody else."""
    people = _acme(client, mailcow)
    mailcow.app_passwords[77] = ("victim@rival.example", MailcowAppPassword(id=77, name="Phone"))
    for name in ("victim%2540rival.example%3Fx@acme.example", "victim%252540rival.example%253Fx@acme.example"):
        address = f"{API}/mailboxes/{name}/app-passwords"
        assert client.get(address, headers=people.member).status_code == 404
        assert client.delete(f"{address}/77", headers=people.owner).status_code == 404
    assert not [c for c in mailcow.calls if "app_password" in c[0]]
    assert 77 in mailcow.app_passwords
    # What an address may really hold still works.
    assert client.get(f"{API}/mailboxes/a.b+c_d-e@acme.example/app-passwords", headers=people.member).status_code == 200
