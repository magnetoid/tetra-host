"""The panel's own email in tests: sending is set up, and nothing leaves the machine."""

import asyncio
from datetime import datetime
from email.message import EmailMessage

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import OutgoingMail, PanelMail
from app.services import outbox
from app.services.secrets import encrypt

SMTP_PASSWORD = "s3cret-smtp"
CONSOLE = "https://console.test"


class Post:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []
        self.passwords: list[str] = []
        self.failing = ""

    def fail(self, text: str = "") -> None:
        """Deliveries from now on fail with this answer of the server, or work again without one."""
        self.failing = text

    def deliver(self, settings: PanelMail, password: str, message: EmailMessage) -> None:
        if self.failing:
            raise outbox.SendFailed(self.failing)
        self.passwords.append(password)
        self.sent.append(message)

    def run(self, now: datetime | None = None) -> int:
        return asyncio.run(outbox.send_due(now))

    def queued(self) -> list[OutgoingMail]:
        async def read():
            async with session_scope() as session:
                return list(await session.scalars(select(OutgoingMail).order_by(OutgoingMail.created_at)))

        return asyncio.run(read())

    def to(self, address: str) -> list[EmailMessage]:
        self.run()
        return [m for m in self.sent if m["To"] == address]


def body(message: EmailMessage) -> str:
    return message.get_content()


def set_up(**changes) -> None:
    async def save():
        async with session_scope() as session:
            row = await session.get(PanelMail, "panel") or PanelMail(id="panel")
            for name, value in {
                "host": "smtp.host.test", "port": 587, "security": "starttls", "username": "no-reply@host.test",
                "password_enc": encrypt(SMTP_PASSWORD), "from_address": "no-reply@host.test",
                "from_name": "Panel", "reply_to": "", "enabled": True, **changes,
            }.items():
                setattr(row, name, value)
            session.add(row)

    asyncio.run(save())


@pytest.fixture
def post(client, monkeypatch) -> Post:
    made = Post()
    monkeypatch.setattr(get_settings(), "console_url", CONSOLE)
    monkeypatch.setattr(outbox, "deliver", made.deliver)
    set_up()
    return made
