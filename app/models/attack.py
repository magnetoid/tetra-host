"""Who attacked which app. CrowdSec finds it in the router's log; ``app/modules/crowdsec`` keeps it."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AttackWatch(Base):
    """CrowdSec on this server. One row, switched by a platform admin."""

    __tablename__ = "attack_watch"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    wanted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # What was started last, so that a new version of it is started too. Empty when none is there.
    runs: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # Encrypted with app/services/secrets.py.
    password_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    feed_key_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # How far the router's log was sent on, a time as Docker writes it.
    read_to: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    # When it last answered, and what it was asked about until then.
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    wanted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    problem: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    # That it stands still was told to the platform's own team.
    told: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Attack(Base):
    """One attack of one address, as far as it was aimed at one host. ``at`` and ``began_at`` are in
    seconds since 1970. Without a ``tenant_id`` no app answers there, and only platform admins see it."""

    __tablename__ = "attacks"
    __table_args__ = (
        UniqueConstraint("ref", "host", name="uq_attacks_ref_host"),
        Index("ix_attacks_tenant_at", "tenant_id", "at"),
        Index("ix_attacks_at", "at"),
        Index("ix_attacks_address", "address"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    # CrowdSec's number of it and when it was found: the numbers begin anew when its data is deleted.
    ref: Mapped[str] = mapped_column(String(80), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    # CrowdSec's name for it, such as "crowdsecurity/http-probing".
    kind: Mapped[str] = mapped_column(String(120), nullable=False)
    address: Mapped[str] = mapped_column(String(45), nullable=False)
    # Two letters, or "" when it isn't known.
    country: Mapped[str] = mapped_column(String(2), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    # The engine's name of the app's stack.
    project: Mapped[str] = mapped_column(String(120), nullable=False)
    requests: Mapped[int] = mapped_column(Integer, nullable=False)
    # What was asked for, as JSON: a list of [method, path, status].
    asked: Mapped[str] = mapped_column(Text, nullable=False)
    began_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AttackNotice(Base):
    """The day a team was last told about many attacks on an app, so that it hears it once a day."""

    __tablename__ = "attack_notices"

    project: Mapped[str] = mapped_column(String(120), primary_key=True)
    at: Mapped[int] = mapped_column(BigInteger, nullable=False)
