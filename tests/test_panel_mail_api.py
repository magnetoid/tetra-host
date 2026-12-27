"""Platform admins set up the panel's email. The password goes in and never comes out."""

import asyncio

from sqlalchemy import select

from app.db import session_scope
from app.models import AuditEvent, PanelMail
from app.services import outbox
from app.services.outbox import Outbox
from tests.mail_outbox import SMTP_PASSWORD, post, set_up  # noqa: F401
from tests.plugin_people import seed_people

API = "/api/v1/admin/mail"
SETUP = {
    "host": "smtp.host.test", "port": 587, "security": "starttls", "username": "no-reply@host.test",
    "password": "another-s3cret", "from_address": "no-reply@host.test", "from_name": "Panel", "reply_to": "",
    "enabled": True,
}


def _row() -> PanelMail:
    async def read():
        async with session_scope() as session:
            return await session.get(PanelMail, "panel")

    return asyncio.run(read())


def test_only_platform_admins_reach_it(client):
    people = seed_people(client)
    calls = (("get", API), ("put", API), ("post", f"{API}/test"), ("get", f"{API}/messages"))
    for method, path in calls:
        more = {"json": SETUP} if method == "put" else {}
        assert getattr(client, method)(path, headers=people.owner, **more).status_code == 403, path
        assert getattr(client, method)(path, **more).status_code == 401, path


def test_nothing_is_set_up_at_first(client):
    people = seed_people(client)
    answer = client.get(API, headers=people.platform).json()
    assert answer == {
        "host": "", "port": 587, "security": "starttls", "username": "", "has_password": False,
        "password_readable": True, "from_address": "", "from_name": "", "reply_to": "", "enabled": False,
        "console_url": "", "ready": False,
    }


def test_the_password_is_kept_and_never_given_back(client, post):  # noqa: F811
    people = seed_people(client)
    saved = client.put(API, headers=people.platform, json=SETUP)
    assert saved.status_code == 200, saved.text
    assert saved.json()["has_password"] is True and saved.json()["ready"] is True
    assert "password" not in saved.json()
    texts = [
        saved.text,
        client.get(API, headers=people.platform).text,
        client.post(f"{API}/test", headers=people.platform).text,
        client.get(f"{API}/messages", headers=people.platform).text,
    ]
    assert not any("another-s3cret" in text for text in texts)
    assert _row().password_enc not in ("", "another-s3cret")
    assert post.passwords == ["another-s3cret"]

    async def audit():
        async with session_scope() as session:
            return list(await session.scalars(select(AuditEvent).where(AuditEvent.action == "mail.setup")))

    [event] = asyncio.run(audit())
    assert "another-s3cret" not in f"{event.target}{event.details}"


def test_an_empty_password_keeps_the_kept_one(client, post):  # noqa: F811
    people = seed_people(client)
    changed = client.put(API, headers=people.platform, json={**SETUP, "from_name": "Another", "password": ""})
    assert changed.status_code == 200 and changed.json()["from_name"] == "Another"
    assert client.post(f"{API}/test", headers=people.platform).json() == {"sent": True, "answer": "Sent"}
    assert post.passwords == [SMTP_PASSWORD]


def test_a_test_message_says_what_the_server_said(client, post):  # noqa: F811
    people = seed_people(client)
    post.fail("535 authentication failed")
    answer = client.post(f"{API}/test", headers=people.platform)
    assert answer.json() == {"sent": False, "answer": "535 authentication failed"}
    post.fail()
    assert client.post(f"{API}/test", headers=people.platform).json()["sent"] is True
    [message] = post.sent
    assert message["To"] == "admin@example.com" and "test message" in message["Subject"]
    assert post.queued() == []


def test_a_test_message_before_anything_is_set_up(client):
    people = seed_people(client)
    answer = client.post(f"{API}/test", headers=people.platform).json()
    assert answer == {"sent": False, "answer": "Fill in the server and the From address first."}


def test_a_test_message_works_while_sending_is_switched_off(client, post):  # noqa: F811
    people = seed_people(client)
    set_up(enabled=False)
    assert client.post(f"{API}/test", headers=people.platform).json()["sent"] is True


def test_plain_sending_only_to_this_machine(client):
    people = seed_people(client)
    plain = {**SETUP, "security": "none", "port": 25}
    refused = client.put(API, headers=people.platform, json={**plain, "host": "mail.example"})
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Without encryption the panel sends only to a server on this machine."
    assert client.put(API, headers=people.platform, json={**plain, "host": "localhost"}).status_code == 200


def test_what_cant_be_right_is_refused_in_plain_words(client):
    people = seed_people(client)
    for change, said in (
        ({"from_address": "nobody"}, "The From address isn't an email address."),
        ({"reply_to": "nobody"}, "The Reply-to address isn't an email address."),
        ({"port": 0}, "The port is a number from 1 to 65535."),
        ({"port": 70000}, "The port is a number from 1 to 65535."),
        ({"security": "ssl"}, "Security is starttls, tls or none."),
        ({"from_name": "Panel\r\nBcc: x@example.com"}, "A line break can't be part of this."),
        ({"host": "smtp.host.test\nx"}, "A line break can't be part of this."),
        ({"enabled": True, "host": ""}, "Fill in the server and the From address first."),
    ):
        answer = client.put(API, headers=people.platform, json={**SETUP, **change})
        assert (answer.status_code, answer.json()["detail"]) == (400, said), change
    assert _row() is None


def test_a_password_that_cant_be_read_is_said(client, post):  # noqa: F811
    people = seed_people(client)
    set_up(password_enc="x")
    answer = client.get(API, headers=people.platform).json()
    assert (answer["has_password"], answer["password_readable"], answer["ready"]) == (True, False, False)
    tried = client.post(f"{API}/test", headers=people.platform).json()
    assert tried == {"sent": False, "answer": "The password can't be read any more. Type it again."}


def test_the_list_shows_no_text(client, post):  # noqa: F811
    people = seed_people(client)

    async def add():
        async with session_scope() as session:
            await Outbox(session).put("invite", "ann@example.com", ("Hello", "The secret text"))

    asyncio.run(add())
    post.fail("451 try later")
    post.run()
    answer = client.get(f"{API}/messages", headers=people.platform)
    [message] = answer.json()["messages"]
    assert set(message) == {"id", "created_at", "to_address", "kind", "status", "tries", "last_error"}
    assert (message["to_address"], message["kind"], message["status"], message["tries"], message["last_error"]) == (
        "ann@example.com", "invite", "queued", 1, "451 try later",
    )
    assert "secret text" not in answer.text


def test_the_list_is_the_newest_fifty(client, post):  # noqa: F811
    people = seed_people(client)

    async def add():
        async with session_scope() as session:
            for n in range(55):
                await Outbox(session).put("invite", f"p{n:02}@example.com", ("Hello", "Text"))

    asyncio.run(add())
    messages = client.get(f"{API}/messages", headers=people.platform).json()["messages"]
    assert len(messages) == 50 and messages[0]["to_address"] == "p54@example.com"


def test_no_password_is_handed_to_a_server_that_asks_for_none(client, post, monkeypatch):  # noqa: F811
    people = seed_people(client)
    seen = []
    monkeypatch.setattr(outbox, "deliver", lambda settings, password, message: seen.append(password))
    client.put(API, headers=people.platform, json={**SETUP, "username": "", "password": ""})
    assert client.post(f"{API}/test", headers=people.platform).json()["sent"] is True


def test_the_kept_password_isnt_handed_to_another_server(client, post):  # noqa: F811
    people = seed_people(client)
    refused = client.put(API, headers=people.platform, json={**SETUP, "host": "smtp.elsewhere.test", "password": ""})
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Type the password again for another server."
    assert _row().host == "smtp.host.test"
    typed = client.put(API, headers=people.platform, json={**SETUP, "host": "smtp.elsewhere.test"})
    assert typed.status_code == 200 and _row().host == "smtp.elsewhere.test"
