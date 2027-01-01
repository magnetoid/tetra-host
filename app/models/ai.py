"""The AI models that the panel offers, and where it gets them."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import BigInteger, Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.times import utc_now

THE_ROW = "panel"


class AiSource(Base):
    """The key that models are asked with. One row, entered by a platform admin."""

    __tablename__ = "ai_source"

    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=THE_ROW)
    key_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class AiModelOn(Base):
    """A model that a platform admin switched on. Without a row it is off."""

    __tablename__ = "ai_models_on"

    model_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class AiAccount(Base):
    """An account that a platform admin lets use the models. The platform's own always may."""

    __tablename__ = "ai_accounts"

    tenant_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class AiKey(Base):
    """A key for ``/ai/v1``, and what it has spent. Its name and project are in its ``TenantResource``.

    Amounts are millionths of a dollar. ``used`` is of ``month``. ``held`` is the most that the requests
    under way can cost, and counts only for the process that ``held_by`` names: another one has ended."""

    __tablename__ = "ai_keys"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    ends_in: Mapped[str] = mapped_column(String(4), nullable=False)
    limit_micro_usd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    month: Mapped[str] = mapped_column(String(7), default="", nullable=False)
    used_micro_usd: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    held_micro_usd: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    held_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
