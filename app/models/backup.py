"""Backups of apps and of the panel itself: when, where to, and what was made.

A backup can be in two places: on this server ("here") and at the storage company ("away").
Each place has its own id for it and its own date until which it is kept.
"""

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

WAITING = "waiting"
RUNNING = "running"
OK = "ok"
ERROR = "error"

SCHEDULED = "scheduled"
MANUAL = "manual"
BEFORE_RESTORE = "before_restore"

FILES = "files"
POSTGRES = "postgres"
MYSQL = "mysql"
PANEL = "panel"
# The kind, the stack, the item and the store of the mail server's backups. No team is called so.
MAIL = "mail"

DEFAULT_TIME = "03:00"
DAYS_HERE = 3
DAYS_AWAY = 30
MAIL_EVERY_HOURS = 6


def utc_now() -> datetime:
    return datetime.now(UTC)


class BackupPlan(Base):
    """When the apps of an environment are backed up. No row means the defaults."""

    __tablename__ = "backup_plans"

    environment_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    time: Mapped[str] = mapped_column(String(5), default=DEFAULT_TIME, nullable=False)  # UTC
    days_here: Mapped[int] = mapped_column(Integer, default=DAYS_HERE, nullable=False)
    days_away: Mapped[int] = mapped_column(Integer, default=DAYS_AWAY, nullable=False)
    paused_apps: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    @classmethod
    def default(cls, environment_id: str, tenant_id: str) -> "BackupPlan":
        return cls(
            environment_id=environment_id, tenant_id=tenant_id, time=DEFAULT_TIME,
            days_here=DAYS_HERE, days_away=DAYS_AWAY, paused_apps="[]",
        )

    @property
    def paused(self) -> list[str]:
        """The apps that stand still while their files are copied."""
        return json.loads(self.paused_apps or "[]")

    @paused.setter
    def paused(self, stacks: Iterable[str]) -> None:
        self.paused_apps = json.dumps(sorted(set(stacks)))


class BackupStore(Base):
    """One team's encrypted repository, in both places. The panel's own has no team ("")."""

    __tablename__ = "backup_stores"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    # Its password, encrypted. The panel's own is the recovery key.
    secret: Mapped[str] = mapped_column(Text, nullable=False)
    ready_here: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ready_away: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # When the space of what was dropped was last freed, in both places.
    tidied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BackupStorage(Base):
    """The one place off the server, and whether the owner has the recovery key."""

    __tablename__ = "backup_storage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    endpoint: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    bucket: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    key_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    secret: Mapped[str] = mapped_column(Text, default="", nullable=False)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A stolen key can't destroy what is there.
    protected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    problem: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    recovery_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # How often the mail server is backed up: every 6 hours, or once a day (24).
    mail_every_hours: Mapped[int] = mapped_column(
        Integer, default=MAIL_EVERY_HOURS, server_default=str(MAIL_EVERY_HOURS), nullable=False
    )


class Backup(Base):
    __tablename__ = "backups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    environment_id: Mapped[str] = mapped_column(String(36), index=True)
    stack: Mapped[str] = mapped_column(String(160), index=True)
    # What of the app: "files:{volume}" or "database:{service}".
    item: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    trigger: Mapped[str] = mapped_column(String(20), default=SCHEDULED, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=WAITING, index=True, nullable=False)
    # What it is doing now, so that a restart knows what to put right.
    step: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    error: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    # Something people should know although it worked, such as no copy on this server.
    note: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    added_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    here_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    here_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    away_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    away_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    away_status: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    away_error: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    away_tried_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Much smaller than the one before it.
    suspicious: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Of the last restore from it: "" (never), running, ok or error.
    restore_status: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    restore_error: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    # The backup of the state just before that restore, which undoes it.
    restore_before_id: Mapped[str] = mapped_column(String(36), default="", nullable=False)
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the team's webhooks were last told that something is wrong with it.
    told_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BackupMailbox(Base):
    """A mailbox that is in a backup of the mail server, and the team it belonged to then. Whoever
    gets the domain later gets nothing from before."""

    __tablename__ = "backup_mailboxes"

    backup_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    address: Mapped[str] = mapped_column(String(255), primary_key=True, index=True)
    domain: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(36), default="", nullable=False)  # "": nobody's
    messages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    quota_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)  # 0: no limit


class MailboxRestore(Base):
    """One mailbox brought back from a backup, into a folder of its own in that mailbox."""

    __tablename__ = "mailbox_restores"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    backup_id: Mapped[str] = mapped_column(String(36), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(36), default="", nullable=False)
    address: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    folder: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=WAITING, index=True, nullable=False)
    error: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    # How many came back. None: not known.
    messages: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
