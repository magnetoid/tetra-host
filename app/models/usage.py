from sqlalchemy import BigInteger, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

# In place of a stack: the whole team. In place of a team: the whole server.
ALL = "*"


class _Use:
    """What a stack used, as sums over ``samples`` measurements, so that they can be added up further.

    The row of ``ALL`` stacks has the team's total: its peak isn't the sum of its apps' peaks. It has a
    measurement for every round, so an app that stood still half the time counts half, and a time
    without any is a gap.
    """

    tenant_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # Hours, or days, since 1970 in UTC.
    at: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, index=True)
    stack: Mapped[str] = mapped_column(String(255), primary_key=True)
    samples: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Thousandths of a processor.
    cpu: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    # Bytes.
    memory: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    memory_most: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class UsageHour(_Use, Base):
    __tablename__ = "usage_hours"


class UsageDay(_Use, Base):
    """``disk`` is in bytes, and ``None`` when it wasn't measured that day."""

    __tablename__ = "usage_days"

    disk: Mapped[int | None] = mapped_column(BigInteger, nullable=True, default=None)
