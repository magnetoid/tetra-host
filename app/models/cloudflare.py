"""Cloudflare accounts that the panel doesn't use, though its token can see them."""

from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.times import utc_now


class UnusedCloudflareAccount(Base):
    """One that a platform admin switched off. Without a row an account is used."""

    __tablename__ = "unused_cloudflare_accounts"

    account_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
