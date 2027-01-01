"""The AI models that the panel offers, and where it gets them."""

from datetime import datetime

from sqlalchemy import DateTime, String, Text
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
