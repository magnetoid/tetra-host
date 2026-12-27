"""Setting up the panel's email, and looking at what it sent. For platform admins."""

import asyncio
from datetime import UTC

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AdminUser, OutgoingMail, PanelMail
from app.models.panel_mail import THE_ROW
from app.modules.panel_mail.schemas import MailMessage, MailSetup, MailSetupIn, TestResult
from app.services import mail_texts, outbox
from app.services.audit import record
from app.services.outbox import THIS_MACHINE, BadHeader, Outbox, SendFailed
from app.services.secrets import decrypt, encrypt

SECURITIES = ("starttls", "tls", "none")
NOT_FILLED_IN = "Fill in the server and the From address first."
UNREADABLE = "The password can't be read any more. Type it again."
SHOWN = 50


class SetupError(Exception):
    """What was typed can't be right. ``str()`` is said to the admin."""


def _is_address(value: str) -> bool:
    name, at, domain = value.partition("@")
    return bool(name and at and domain) and "@" not in domain and not any(c.isspace() for c in value)


def _checked(given: MailSetupIn) -> MailSetupIn:
    texts = {
        name: getattr(given, name) for name in ("host", "username", "from_address", "from_name", "reply_to")
    }
    if any("\r" in text or "\n" in text for text in (*texts.values(), given.password)):
        raise SetupError("A line break can't be part of this.")
    clean = given.model_copy(update={name: text.strip() for name, text in texts.items()})
    if clean.security not in SECURITIES:
        raise SetupError("Security is starttls, tls or none.")
    if not 1 <= clean.port <= 65535:
        raise SetupError("The port is a number from 1 to 65535.")
    if clean.from_address and not _is_address(clean.from_address):
        raise SetupError("The From address isn't an email address.")
    if clean.reply_to and not _is_address(clean.reply_to):
        raise SetupError("The Reply-to address isn't an email address.")
    if clean.security == "none" and clean.host and clean.host not in THIS_MACHINE:
        raise SetupError("Without encryption the panel sends only to a server on this machine.")
    if clean.enabled and not (clean.host and clean.from_address):
        raise SetupError(NOT_FILLED_IN)
    return clean


class PanelMailService:
    def __init__(self, session: AsyncSession, admin: AdminUser) -> None:
        self.session = session
        self.admin = admin
        self.outbox = Outbox(session)

    async def show(self) -> MailSetup:
        row = await self.outbox.settings() or PanelMail(
            id=THE_ROW, host="", port=587, security="starttls", username="", password_enc="",
            from_address="", from_name="", reply_to="", enabled=False,
        )
        return MailSetup(
            host=row.host, port=row.port, security=row.security, username=row.username,
            has_password=bool(row.password_enc),
            password_readable=not row.password_enc or decrypt(row.password_enc) != "",
            from_address=row.from_address, from_name=row.from_name, reply_to=row.reply_to, enabled=row.enabled,
            console_url=get_settings().console_url, ready=await self.outbox.is_on(),
        )

    async def save(self, given: MailSetupIn) -> MailSetup:
        clean = _checked(given)
        row = await self.outbox.settings()
        if row is None:
            row = PanelMail(id=THE_ROW, password_enc="")
            self.session.add(row)
        if row.password_enc and not clean.password and clean.host != row.host:
            # Or whoever sits at an admin's screen could have the kept password sent to a server of theirs.
            raise SetupError("Type the password again for another server.")
        for name in ("host", "port", "security", "username", "from_address", "from_name", "reply_to", "enabled"):
            setattr(row, name, getattr(clean, name))
        if clean.password:
            row.password_enc = encrypt(clean.password)
        record(self.session, self.admin, "mail.setup", "panel", "on" if row.enabled else "off")
        await self.session.flush()
        return await self.show()

    async def test(self) -> TestResult:
        """One message to the admin's own address, now, past the outbox: the answer is the server's."""
        row = await self.outbox.settings()
        if row is None or not (row.host and row.from_address):
            return TestResult(sent=False, answer=NOT_FILLED_IN)
        password = decrypt(row.password_enc)
        if row.password_enc and not password:
            return TestResult(sent=False, answer=UNREADABLE)
        try:
            message = outbox.build(row, self.admin.email, *mail_texts.test_message())
            await asyncio.to_thread(outbox.deliver, row, password, message)
        except (SendFailed, BadHeader) as exc:
            return TestResult(sent=False, answer=str(exc))
        return TestResult(sent=True, answer="Sent")

    async def messages(self) -> list[MailMessage]:
        rows = await self.session.scalars(
            select(OutgoingMail).order_by(OutgoingMail.created_at.desc(), OutgoingMail.id).limit(SHOWN)
        )
        return [
            MailMessage(
                id=row.id,
                created_at=row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=UTC),
                to_address=row.to_address, kind=row.kind, status=row.status, tries=row.tries,
                last_error=row.last_error,
            )
            for row in rows
        ]
