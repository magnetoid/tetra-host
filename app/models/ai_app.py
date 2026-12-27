from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

ACCESS = "access"
REFRESH = "refresh"


class AiAppCode(Base):
    """What an AI app gets when a person says yes, and changes once for its tokens."""

    __tablename__ = "ai_app_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    # The `ApiToken` that this makes a connection of.
    connection_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(2000), nullable=False)
    # The hash of a secret that only the app which asked has (PKCE).
    challenge: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AiAppToken(Base):
    """An access token, or the refresh token that gives the next pair. Used refresh tokens stay for
    as long as the connection: one that comes again is how a stolen one shows."""

    __tablename__ = "ai_app_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    connection_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    # The refresh token it was given for. "" for the first pair.
    came_from: Mapped[str] = mapped_column(String(36), index=True, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    # A refresh token lasts as long as its connection.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Its answer was lost on the way, and another pair was given instead.
    replaced: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
