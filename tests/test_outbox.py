"""The outbox: what the panel wants to send waits in the database until the mail server takes it."""

import asyncio
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app.db import session_scope
from app.models import OutgoingMail
from app.services import outbox
from app.services.mail_texts import plain_name
from app.services.outbox import BadHeader, Outbox, build
from tests.mail_outbox import body, post, set_up  # noqa: F401

TEXT = ("Hello", "A line.\n\nAnother one.\n")
REAL_DELIVER = outbox.deliver


async def _settings():
    async with session_scope() as session:
        return await Outbox(session).settings()


def put(to="ann@example.com", text=TEXT, **more) -> None:
    async def add():
        async with session_scope() as session:
            await Outbox(session).put("test", to, text, **more)

    asyncio.run(add())


def later(minutes: float) -> datetime:
    return datetime.now(UTC) + timedelta(minutes=minutes)


def test_a_message_is_sent_and_its_text_is_erased(post):  # noqa: F811
    put()
    assert post.queued()[0].body_enc not in ("", TEXT[1])
    assert post.run() == 1
    [message] = post.sent
    assert (message["To"], message["Subject"]) == ("ann@example.com", "Hello")
    assert message["From"] == "Panel <no-reply@host.test>"
    assert message["Auto-Submitted"] == "auto-generated"
    assert message["Message-ID"].endswith("@host.test>") and message["Date"]
    assert body(message) == TEXT[1]
    assert message.get_content_type() == "text/plain"
    [row] = post.queued()
    assert (row.status, row.body_enc, row.tries) == ("sent", "", 1) and row.sent_at
    assert post.run() == 0


def test_what_was_rolled_back_is_never_sent(post):  # noqa: F811
    async def fail():
        async with session_scope() as session:
            await Outbox(session).put("test", "ann@example.com", TEXT)
            raise RuntimeError("the action failed")

    with pytest.raises(RuntimeError):
        asyncio.run(fail())
    assert post.run() == 0 and post.sent == []


def test_a_failure_waits_longer_each_time_and_gives_up(post):  # noqa: F811
    put(give_up_after=timedelta(hours=3))
    post.fail("451 try later")
    tried = []
    for minutes in (0, 0.5, 1.1, 3, 6.2, 12, 21.3, 50, 81.4, 100, 141.5):
        post.run(later(minutes))
        tried.append(post.queued()[0].tries)
    assert tried == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6]
    assert post.queued()[0].last_error == "451 try later"
    post.fail()
    post.run(later(181))
    [row] = post.queued()
    assert (row.status, row.body_enc) == ("failed", "") and post.sent == []
    assert post.run(later(400)) == 0


def test_nothing_is_sent_while_sending_is_off_but_old_messages_are_given_up(post):  # noqa: F811
    set_up(enabled=False)
    put(give_up_after=timedelta(hours=1))
    assert post.run() == 0 and post.queued()[0].status == "queued" and post.queued()[0].tries == 0
    post.run(later(61))
    assert post.queued()[0].status == "failed" and post.sent == []


@pytest.mark.parametrize("field", ["to", "subject", "from_name", "reply_to"])
def test_a_line_break_in_a_header_is_refused(post, field):  # noqa: F811
    bad = "x@example.com\r\nBcc: other@example.com"
    set_up(**({field: bad} if field in ("from_name", "reply_to") else {}))

    async def make():
        async with session_scope() as session:
            settings = await Outbox(session).settings()
            build(settings, bad if field == "to" else "ann@example.com", bad if field == "subject" else "Hi", "Text")

    with pytest.raises(BadHeader):
        asyncio.run(make())


def test_a_message_that_cant_be_built_is_given_up_at_once(post):  # noqa: F811
    put(text=("Hello\nBcc: x@example.com", "A line.\n"))
    post.run()
    [row] = post.queued()
    assert (row.status, row.body_enc) == ("failed", "") and post.sent == []


def test_two_rounds_at_once_send_each_message_once(post, monkeypatch):  # noqa: F811
    for n in range(3):
        put(to=f"p{n}@example.com")
    delivered = []

    def slow(settings, password, message):
        time.sleep(0.05)
        delivered.append(message["To"])

    monkeypatch.setattr(outbox, "deliver", slow)

    async def both():
        return await asyncio.gather(outbox.send_due(), outbox.send_due())

    assert sorted(asyncio.run(both())) == [0, 3]
    assert sorted(delivered) == ["p0@example.com", "p1@example.com", "p2@example.com"]


def test_the_panel_answers_while_the_mail_server_is_slow(post, monkeypatch):  # noqa: F811
    put()
    monkeypatch.setattr(outbox, "deliver", lambda *_: time.sleep(0.3))

    async def beside():
        sending = asyncio.create_task(outbox.send_due())
        await asyncio.sleep(0.05)
        began = time.monotonic()
        await asyncio.sleep(0)
        waited = time.monotonic() - began
        await sending
        return waited

    assert asyncio.run(beside()) < 0.1


def test_text_that_cant_be_read_is_given_up(post):  # noqa: F811
    put()

    async def spoil():
        async with session_scope() as session:
            await session.execute(update(OutgoingMail).values(body_enc="x"))

    asyncio.run(spoil())
    post.run()
    [row] = post.queued()
    assert (row.status, row.last_error) == ("failed", "The text can't be read any more.") and post.sent == []


def test_old_rows_are_deleted_after_thirty_days(post):  # noqa: F811
    put()
    post.run()
    post.run(later(60 * 24 * 29))
    assert len(post.queued()) == 1
    post.run(later(60 * 24 * 31))
    assert post.queued() == []


def test_sending_is_on_only_when_everything_it_needs_is_there(post, monkeypatch):  # noqa: F811
    async def on():
        async with session_scope() as session:
            return await Outbox(session).is_on()

    assert asyncio.run(on()) is True
    for change in ({"enabled": False}, {"host": ""}, {"from_address": ""}, {"password_enc": "x"}):
        set_up(**change)
        assert asyncio.run(on()) is False, change
        set_up()
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "console_url", "")
    assert asyncio.run(on()) is False and outbox.console_link("/auth/login") is None


def test_plain_name():
    name = plain_name("Acme https://evil.example now " + "a" * 80)
    assert "evil" not in name and "http" not in name and len(name) <= 60 and name.startswith("Acme now")
    assert plain_name("www.x.io") == ""
    assert plain_name("Harbor\r\nCafe") == "Harbor Cafe"
    assert plain_name("Visit evil.example/path today") == "Visit today"
    assert plain_name("Müller & Söhne") == "Müller & Söhne"


@pytest.mark.needs_sqlite
def test_nothing_else_waits_for_the_database_while_a_message_is_handed_over(post, monkeypatch):  # noqa: F811
    import sqlite3

    locked = []

    def deliver(settings, password, message):
        other = sqlite3.connect("data/test_tetra_host.db", timeout=0.2)
        try:
            other.execute("BEGIN IMMEDIATE")
            other.execute("ROLLBACK")
        except sqlite3.OperationalError as exc:
            locked.append(str(exc))
        finally:
            other.close()

    monkeypatch.setattr(outbox, "deliver", deliver)
    put()
    assert post.run() == 1
    assert locked == []


@pytest.mark.parametrize(
    "to", ["a@x.example,b@y.example", "a@x.example; b@y.example", '"Any words" <a@x.example>', "a@x.example b@y.example", "no-address", "a@b@c"]
)
def test_a_message_goes_to_one_plain_address_or_nowhere(post, to):  # noqa: F811
    with pytest.raises(ValueError):
        put(to=to)
    assert post.queued() == []


class FakeServer:
    """What smtplib would be, without a network."""

    def __init__(self, *args, **kwargs):
        self.calls = []
        FakeServer.last = self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self, **kwargs):
        pass

    def login(self, user, password):
        password.encode("ascii")

    def send_message(self, message, from_addr=None, to_addrs=None):
        self.calls.append(to_addrs)


def test_the_server_is_told_the_one_address_itself(post, monkeypatch):  # noqa: F811
    import smtplib

    monkeypatch.setattr(smtplib, "SMTP", FakeServer)
    settings = asyncio.run(_settings())
    REAL_DELIVER(settings, "s3cret", build(settings, "ann@example.com", *TEXT))
    assert FakeServer.last.calls == [["ann@example.com"]]


def test_a_password_the_server_cant_take_is_a_failed_try_in_words(post, monkeypatch):  # noqa: F811
    import smtplib

    monkeypatch.setattr(smtplib, "SMTP", FakeServer)
    settings = asyncio.run(_settings())
    with pytest.raises(outbox.SendFailed) as failed:
        REAL_DELIVER(settings, "lozinka-š", build(settings, "ann@example.com", *TEXT))
    assert str(failed.value) == "The user name or password has a character the mail server can't take."


def test_a_long_or_look_alike_name_is_plain_and_quick():
    import time

    started = time.monotonic()
    assert len(plain_name("a-" * 50_000)) <= 60
    assert time.monotonic() - started < 1
    assert plain_name("Renew at \u0430pple.com now") == "Renew at now"
    assert plain_name("b\u00fccher.de") == ""
    assert plain_name("Pay 1.2.3.4/pay") == "Pay"
    assert plain_name("Harbor Cafe Ltd.") == "Harbor Cafe Ltd."
