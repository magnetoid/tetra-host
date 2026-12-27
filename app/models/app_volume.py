from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.deployment import utc_now


class AppVolume(Base):
    """A folder that an app from Git keeps through its deploys (``app/services/app_volumes.py``)."""

    __tablename__ = "app_volumes"
    __table_args__ = (UniqueConstraint("tenant_id", "project", "name", name="uq_app_volumes_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), default="", nullable=False, index=True)
    project: Mapped[str] = mapped_column(String(255), nullable=False)
    # Docker calls the volume ``<project>_<name>``, so the name never changes.
    name: Mapped[str] = mapped_column(String(30), nullable=False)
    path: Mapped[str] = mapped_column(String(200), nullable=False)
    # What isn't attached keeps its files, and the next version doesn't get it.
    attached: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # A version of the app has had it, so what is in it may never be cleared for a new copy.
    used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Files are on their way into it and the app still has them all: a copy that was cut off is made
    # again, whatever is in the volume.
    copying: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
