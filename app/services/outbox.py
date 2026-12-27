"""The panel's outgoing email.

Nothing sends directly. ``Outbox.put`` writes a row in the caller's transaction, so an action
never fails because of mail and nothing is sent for what was rolled back. ``send_due`` delivers
what waits: once a minute beside the scheduler, and at once after a commit that queued something.
"""

import asyncio
import logging
import re
import smtplib
import ssl
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid

from sqlalchemy import delete, event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models.panel_mail import (
    MAIL_FAILED,
    MAIL_QUEUED,
    MAIL_SENT,
    THE_ROW,
    OutgoingMail,
    PanelMail,
)
from app.services.secrets import decrypt, encrypt

logger = logging.getLogger(__name__)

# Minutes before the second, third, fourth and every later try.
WAITS = (1, 5, 15, 60)
TIME_LIMIT = 15
KEPT = timedelta(days=30)
THIS_MACHINE = ("localhost", "127.0.0.1", "::1")
UNREADABLE = "The text can't be read any more."


class SendFailed(Exception):
    """The mail server didn't take the message. ``str()`` is its short answer."""


class BadHeader(ValueError):
    """Something that goes into a header holds a line break."""


_PLAIN_ADDRESS = re.compile(r"""[^\s@/:,;<>"'()\\]+@[^\s@/:,;<>"'()\\]+""")


def one_address(value: str) -> bool:
    """Whether this is one plain address: no list of them, no name beside it, nothing like a link."""
    return len(value) <= 254 and _PLAIN_ADDRESS.fullmatch(value) is not None


def console_link(path: str) -> str | None:
    """A link into the console, or None while the panel doesn't know where the console is."""
    start = get_settings().console_url
    return f"{start}{path}" if start else None


def _one_line(value: str) -> str:
    if "\r" in value or "\n" in value:
        raise BadHeader("A line break in a header.")
    return value


def build(settings: PanelMail, to: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    sender = _one_line(settings.from_address)
    message["From"] = formataddr((_one_line(settings.from_name), sender))
    message["To"] = _one_line(to)
    message["Subject"] = _one_line(subject)
    if settings.reply_to:
        message["Reply-To"] = _one_line(settings.reply_to)
    message["Date"] = format_datetime(datetime.now(UTC))
    message["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2] or "localhost")
    message["Auto-Submitted"] = "auto-generated"
    message.set_content(body)
    return message


def _answer(exc: Exception) -> str:
    if isinstance(exc, smtplib.SMTPResponseException):
        said = exc.smtp_error.decode("utf-8", "replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
        return f"{exc.smtp_code} {said}".strip()
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "The server refused the address."
    if isinstance(exc, TimeoutError):
        return "The server didn't answer in time."
    if isinstance(exc, ssl.SSLError):
        return "The secure connection couldn't be made."
    return str(exc) or type(exc).__name__


def deliver(settings: PanelMail, password: str, message: EmailMessage) -> None:
    """Hand one message to the server. Blocks, so it is run in a thread."""
    try:
        if settings.security == "tls":
            server = smtplib.SMTP_SSL(
                settings.host, settings.port, timeout=TIME_LIMIT, context=ssl.create_default_context()
            )
        else:
            server = smtplib.SMTP(settings.host, settings.port, timeout=TIME_LIMIT)
        with server:
            if settings.security == "starttls":
                server.starttls(context=ssl.create_default_context())
            elif settings.security != "tls" and settings.host not in THIS_MACHINE:
                raise SendFailed("Without encryption the panel sends only to a server on this machine.")
            if settings.username:
                server.login(settings.username, password)
            # The one address itself, never whatever a header could be read as.
            server.send_message(message, to_addrs=[str(message["To"])])
    except SendFailed:
        raise
    except UnicodeEncodeError as exc:
        raise SendFailed("The user name or password has a character the mail server can't take.") from exc
    except Exception as exc:  # noqa: BLE001 — whatever it is, this try failed and the next message has its turn
        raise SendFailed(" ".join(_answer(exc).split())[:300]) from exc


def _readable(settings: PanelMail) -> bool:
    return not settings.password_enc or decrypt(settings.password_enc) != ""


def ready(settings: PanelMail | None) -> bool:
    """Whether messages can go out through these settings."""
    return bool(
        settings and settings.enabled and settings.host and settings.from_address and _readable(settings)
    )


_started = False
_lock = asyncio.Lock()
_kicks: set[asyncio.Task] = set()


def start() -> None:
    """From now on a commit that queued something starts a sending at once."""
    global _started
    _started = True


async def stop() -> None:
    global _started
    _started = False
    for task in list(_kicks):
        task.cancel()
    await asyncio.gather(*_kicks, return_exceptions=True)


def _kick(*_) -> None:
    if not _started:
        return
    try:
        task = asyncio.get_running_loop().create_task(_send_quietly())
    except RuntimeError:  # no loop here: the round of the next minute sends it
        return
    _kicks.add(task)
    task.add_done_callback(_kicks.discard)


async def _send_quietly() -> None:
    try:
        await send_due()
    except Exception:  # noqa: BLE001 — the round of the next minute tries again
        logger.exception("the panel's email couldn't be sent")


class Outbox:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def settings(self) -> PanelMail | None:
        return await self.session.get(PanelMail, THE_ROW)

    async def is_on(self) -> bool:
        """Sending is set up, and links can be made."""
        return bool(get_settings().console_url) and ready(await self.settings())

    async def can_send(self) -> bool:
        """Sending is set up. Enough for a message without a link."""
        return ready(await self.settings())

    async def tell(self, kind: str, to: str, text: tuple[str, str], **more) -> bool:
        """Queue a message if email is set up. Never fails: what the person did counts, with or
        without the message about it."""
        try:
            if not await self.can_send():
                return False
            await self.put(kind, to, text, **more)
        except Exception:  # noqa: BLE001 — see above
            logger.exception("a message couldn't be queued (%s)", kind)
            return False
        return True

    async def put(
        self,
        kind: str,
        to: str,
        text: tuple[str, str],
        *,
        tenant_id: str | None = None,
        give_up_after: timedelta = timedelta(days=1),
    ) -> OutgoingMail:
        """Queue one message. It goes out after the caller's transaction is saved."""
        if not one_address(to):
            raise BadHeader("Not one plain address.")
        subject, body = text
        now = datetime.now(UTC)
        row = OutgoingMail(
            tenant_id=tenant_id, to_address=to, kind=kind, subject=subject[:255], body_enc=encrypt(body),
            next_try_at=now, give_up_at=now + give_up_after, created_at=now,
        )
        self.session.add(row)
        sync = self.session.sync_session
        if not sync.info.get("mail_kick"):
            sync.info["mail_kick"] = True
            event.listen(sync, "after_commit", _kick, once=True)
            event.listen(sync, "after_commit", lambda *_: sync.info.pop("mail_kick", None), once=True)
        return row


def _aware(when: datetime) -> datetime:
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _give_up(row: OutgoingMail, why: str = "") -> None:
    row.status, row.body_enc = MAIL_FAILED, ""
    if why:
        row.last_error = why


async def send_due(now: datetime | None = None) -> int:
    """Send what waits and is due. Returns how many went out. One round at a time: a second one
    that comes meanwhile does nothing."""
    if _lock.locked():
        return 0
    async with _lock:
        return await _round(now or datetime.now(UTC))


async def _round(now: datetime) -> int:
    sent = 0
    async with session_scope() as session:
        await session.execute(delete(OutgoingMail).where(OutgoingMail.created_at < now - KEPT))
        settings = await session.get(PanelMail, THE_ROW)
        on = ready(settings)
        password = decrypt(settings.password_enc) if on else ""
        waiting = list(
            await session.scalars(
                select(OutgoingMail).where(OutgoingMail.status == MAIL_QUEUED).order_by(OutgoingMail.created_at)
            )
        )
        # Saved before any message is handed over: nothing else waits for the database meanwhile.
        await session.commit()
        for row in waiting:
            if _aware(row.give_up_at) <= now:
                _give_up(row)
            elif on and _aware(row.next_try_at) <= now:
                sent += await _try(settings, password, row, now)
            await session.commit()
    return sent


async def _try(settings: PanelMail, password: str, row: OutgoingMail, now: datetime) -> int:
    body = decrypt(row.body_enc)
    if not body:
        _give_up(row, UNREADABLE)
        return 0
    row.tries += 1
    try:
        message = build(settings, row.to_address, row.subject, body)
    except BadHeader as exc:
        _give_up(row, str(exc))
        return 0
    try:
        await asyncio.to_thread(deliver, settings, password, message)
    except SendFailed as exc:
        row.last_error = str(exc)[:300]
        row.next_try_at = now + timedelta(minutes=WAITS[min(row.tries, len(WAITS)) - 1])
        return 0
    row.status, row.body_enc, row.sent_at, row.last_error = MAIL_SENT, "", now, ""
    return 1
