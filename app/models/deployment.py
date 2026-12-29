from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, ColumnElement, DateTime, String, Text, or_
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.times import utc_now

# Deployment status — the small, legible state model (Vercel-style).
STATUS_QUEUED = "queued"
STATUS_BUILDING = "building"
STATUS_READY = "ready"
STATUS_ERROR = "error"
STATUS_CANCELLED = "cancelled"  # stopped by the user before the new version started

# What a deployment was: a build, an older image started again, or a preview's commit.
KIND_DEPLOYMENT = "deployment"
KIND_ROLLBACK = "rollback"
KIND_MADE_LIVE = "made_live"

# ``builder`` of an app that did not come from Git.
BUILDER_IMPORT = "import"
BUILDER_TEMPLATE = "app"


class Deployment(Base):
    """A git build+run for a tenant. Built asynchronously; the row carries live status + log tail."""

    __tablename__ = "deployments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    project: Mapped[str] = mapped_column(String(120), index=True)
    git_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    ref: Mapped[str] = mapped_column(String(120), default="main", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=STATUS_QUEUED, nullable=False)
    builder: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    image: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    commit: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    domain: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    port: Mapped[int] = mapped_column(default=0, nullable=False)
    log: Mapped[str] = mapped_column(Text, default="", nullable=False)
    error: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    kind: Mapped[str] = mapped_column(
        String(20), default=KIND_DEPLOYMENT, server_default=KIND_DEPLOYMENT, nullable=False
    )
    commit_message: Mapped[str] = mapped_column(String(300), default="", server_default="", nullable=False)
    commit_author: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    # Who asked for it in the panel. Empty for a push, where the commit's author is who did it.
    started_by: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    # See app/modules/deploys/steps.py. Empty for deployments from before steps were kept.
    steps: Mapped[list] = mapped_column(JSON, default=list, server_default="[]", nullable=False)
    live_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # See app/modules/deploys/variables_seen.py. None for deployments from before this was kept.
    variables_seen: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    # Set when the app is removed: kept, but no longer anybody's history.
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


def went_live() -> ColumnElement[bool]:
    """Also a version that failed only after it took over, and stayed."""
    return or_(Deployment.status == STATUS_READY, Deployment.live_at.is_not(None))
