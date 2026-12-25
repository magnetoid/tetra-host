"""backups of apps and of the panel, on the server and off it

Revision ID: 0021_backups
Revises: 0020_plugin_settings
Create Date: 2026-12-23

Four new tables. Nothing that exists is changed: managed databases keep ``database_backups``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0021_backups"
down_revision: str | None = "0020_plugin_settings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _text(name: str, length: int, default: str | None = "", **more) -> sa.Column:
    return sa.Column(name, sa.String(length), nullable=False, server_default=default, **more)


def _when(name: str, *, nullable: bool = True, **more) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, **more)


def _yes_or_no(name: str) -> sa.Column:
    return sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false())


def _number(name: str, kind: type[sa.Integer] = sa.Integer, default: str = "0") -> sa.Column:
    return sa.Column(name, kind(), nullable=False, server_default=default)


def upgrade() -> None:
    # The app makes missing tables when it starts, so they may be there already.
    there = set(sa.inspect(op.get_bind()).get_table_names())
    if "backup_plans" not in there:
        op.create_table(
            "backup_plans",
            sa.Column("environment_id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
            _text("time", 5, "03:00"),
            _number("days_here", default="3"),
            _number("days_away", default="30"),
            sa.Column("paused_apps", sa.Text(), nullable=False, server_default="[]"),
        )
    if "backup_stores" not in there:
        op.create_table(
            "backup_stores",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(36), nullable=False, unique=True),
            sa.Column("secret", sa.Text(), nullable=False),
            _yes_or_no("ready_here"),
            _yes_or_no("ready_away"),
            _when("tidied_at"),
        )
    if "backup_storage" not in there:
        op.create_table(
            "backup_storage",
            sa.Column("id", sa.Integer(), primary_key=True),
            _text("endpoint", 255),
            _text("bucket", 255),
            _text("key_id", 255),
            sa.Column("secret", sa.Text(), nullable=False, server_default=""),
            _when("checked_at"),
            _yes_or_no("protected"),
            _text("problem", 500),
            _when("recovery_confirmed_at"),
        )
    if "backups" not in there:
        op.create_table(
            "backups",
            sa.Column("id", sa.String(36), primary_key=True),
            _text("tenant_id", 36, None, index=True),
            _text("environment_id", 36, None, index=True),
            _text("stack", 160, None, index=True),
            _text("item", 255, None),
            _text("kind", 20, None),
            _text("label", 255),
            _text("trigger", 20, "scheduled"),
            _text("status", 20, "waiting", index=True),
            _text("step", 20),
            _text("error", 500),
            _text("note", 500),
            _number("size_bytes", sa.BigInteger),
            _number("added_bytes", sa.BigInteger),
            _text("here_id", 64),
            _when("here_until"),
            _text("away_id", 64),
            _when("away_until"),
            _text("away_status", 20),
            _text("away_error", 500),
            _when("away_tried_at"),
            _yes_or_no("suspicious"),
            _text("restore_status", 20),
            _text("restore_error", 500),
            _text("restore_before_id", 36),
            _when("restored_at"),
            _when("told_at"),
            _when("created_at", nullable=False, index=True),
            _when("finished_at"),
        )


def downgrade() -> None:
    for table in ("backups", "backup_storage", "backup_stores", "backup_plans"):
        op.drop_table(table)
