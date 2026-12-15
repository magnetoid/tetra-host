from uuid import uuid4

from sqlalchemy import Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AppSettings(Base):
    """How one app from Git is fetched, built and checked. Empty means the usual way.

    ``project`` is the engine stack name, as on ``deployments``. There is no row until
    somebody changes something.
    """

    __tablename__ = "app_settings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "project", name="uq_app_settings_tenant_project"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    project: Mapped[str] = mapped_column(String(120), nullable=False)
    repository: Mapped[str] = mapped_column(String(500), default="", server_default="", nullable=False)
    branch: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    folder: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    build_command: Mapped[str] = mapped_column(String(500), default="", server_default="", nullable=False)
    start_command: Mapped[str] = mapped_column(String(500), default="", server_default="", nullable=False)
    health_path: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    health_seconds: Mapped[int] = mapped_column(Integer, default=60, server_default="60", nullable=False)
