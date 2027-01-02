from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.times import utc_now


class PluginSwitch(Base):
    """Somebody switched a plugin on or off, for one team or for the whole platform.

    No row means on, except for a plugin that ``starts_off``. ``tenant_id`` is ``""`` for the platform rather than NULL, because NULLs
    don't count as equal in a unique constraint.
    """

    __tablename__ = "plugin_state"
    __table_args__ = (UniqueConstraint("tenant_id", "plugin_key", name="uq_plugin_state_tenant_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    plugin_key: Mapped[str] = mapped_column(String(40), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(36), default="", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    changed_by: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class PluginSettings(Base):
    """What a team set for one plugin. Only what somebody changed is in ``values``."""

    __tablename__ = "plugin_settings"

    tenant_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    plugin_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    values: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
