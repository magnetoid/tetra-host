from uuid import uuid4

from sqlalchemy import BigInteger, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AnalyticsSite(Base):
    """What an app's numbers are kept under. ``project`` is the engine stack name, as on
    ``deployments``."""

    __tablename__ = "analytics_sites"
    __table_args__ = (
        UniqueConstraint("tenant_id", "project", name="uq_analytics_sites_tenant_project"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    project: Mapped[str] = mapped_column(String(120), nullable=False)


class PageView(Base):
    """One page that was opened. ``at`` is in seconds since 1970, so every database can count with
    it. ``visitor`` is made with a secret that is gone the next day: it leads to nobody."""

    __tablename__ = "page_views"
    __table_args__ = (Index("ix_page_views_site_at", "site_id", "at"),)

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    site_id: Mapped[str] = mapped_column(String(32), nullable=False)
    at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    # The website the visitor came from, without its page. Empty when unknown.
    referrer: Mapped[str] = mapped_column(String(255), nullable=False)
    visitor: Mapped[str] = mapped_column(String(32), nullable=False)


class AppRequests(Base):
    """Everything the router answered for an app in one hour, robots, pictures and scripts too.
    ``hour`` is in hours since 1970. ``failed`` are answers of 500 and above."""

    __tablename__ = "app_requests"

    site_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    hour: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    requests: Mapped[int] = mapped_column(BigInteger, nullable=False)
    robots: Mapped[int] = mapped_column(BigInteger, nullable=False)
    failed: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)


class RouterLogPlace(Base):
    """How far the router's log was read, in the only row: the time Docker gave the last line."""

    __tablename__ = "router_log_place"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    read_to: Mapped[str] = mapped_column(String(40), nullable=False)


class AnalyticsSecret(Base):
    """The secret of today, in the only row. In the database so that a restart of the panel doesn't
    count everybody again."""

    __tablename__ = "analytics_secret"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[str] = mapped_column(String(10), nullable=False)
    secret: Mapped[str] = mapped_column(String(64), nullable=False)
