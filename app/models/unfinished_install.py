from datetime import UTC, datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UnfinishedInstall(Base):
    """A template or a database that Docker is starting for the first time. It is recorded before that
    ends, so when the panel is killed meanwhile, this says at the next start what to take back."""

    __tablename__ = "unfinished_installs"

    # Of its `TenantResource` or `ManagedDatabase`: another one may have the same name later.
    record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
