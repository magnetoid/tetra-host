from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.deployment import utc_now


class KeptData(Base):
    """An app was removed, and its volumes are still on the server.

    Docker gives them to whatever is next started under the same name, so as long as the row is
    here nobody gets that name (``app/services/kept_data.py``).
    """

    __tablename__ = "kept_data"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), default="", nullable=False, index=True)
    # As long as the names an app can have elsewhere (``workspace_apps.external_id``).
    stack: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    environment_id: Mapped[str] = mapped_column(String(36), default="", nullable=False, index=True)
    volumes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    removed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
