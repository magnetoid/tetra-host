"""The panel's own email: how it is sent, what waits to be sent, and links for a new password."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

THE_ROW = "panel"
MAIL_QUEUED = "queued"
MAIL_SENT = "sent"
MAIL_FAILED = "failed"


def utc_now() -> datetime:
    return datetime.now(UTC)


def _id() -> str:
    return str(uuid4())


class PanelMail(Base):
    """The SMTP server that the panel sends through. One row, set up by a platform admin."""

    __tablename__ = "panel_mail"

    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=THE_ROW)
    host: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    port: Mapped[int] = mapped_column(Integer, default=587, nullable=False)
    # starttls, tls, or none (for a server on this machine only).
    security: Mapped[str] = mapped_column(String(10), default="starttls", nullable=False)
    username: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    # Encrypted with app/services/secrets.py. Never leaves the backend.
    password_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    from_address: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    from_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    reply_to: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class OutgoingMail(Base):
    """A message that waits to be sent, or was. Its text is encrypted, and erased once it is sent or given up."""

    __tablename__ = "outgoing_mail"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    # The team that it is about, for a sender of their own one day. Empty for the platform's.
    tenant_id: Mapped[str | None] = mapped_column(String(36), index=True)
    to_address: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(10), default=MAIL_QUEUED, index=True, nullable=False)
    tries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_try_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    give_up_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_error: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PasswordReset(Base):
    """A link for a new password. Only the SHA-256 of what is in the link is kept."""

    __tablename__ = "password_resets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    admin_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
