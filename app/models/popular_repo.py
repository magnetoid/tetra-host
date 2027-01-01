from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PopularRepo(Base):
    """A project on GitHub that people host themselves, as the last daily count found it."""

    __tablename__ = "popular_repos"

    # GitHub's own number for it, which stays when its name changes.
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    repo: Mapped[str] = mapped_column(String(140), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    stars: Mapped[int] = mapped_column(Integer, nullable=False)
    # In one day. None when there was no count shortly before.
    gained: Mapped[int | None] = mapped_column(Integer, nullable=True)
    counted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # By a platform admin, for everybody.
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
