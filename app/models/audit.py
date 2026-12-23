from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

# The AI app that a change is being made through. Every event takes it from here, so nobody who
# writes one has to think of it. Work started meanwhile keeps it, such as a deployment.
through: ContextVar[str] = ContextVar("through", default="")


def utc_now() -> datetime:
    return datetime.now(UTC)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    # The team of the person who made the change. Empty for events from before 2026-12-16, and for
    # those that nobody's team is known of: only platform admins see them.
    tenant_id: Mapped[str | None] = mapped_column(String(36), index=True)
    actor_email: Mapped[str] = mapped_column(String(255), default="system", nullable=False)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    target: Mapped[str] = mapped_column(String(255), nullable=False)
    details: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # The name of the AI app that did it for the person. Empty when they did it themselves.
    through: Mapped[str] = mapped_column(
        String(120), default=lambda: through.get(), server_default="", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
