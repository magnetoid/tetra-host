"""backups of the mail server

Revision ID: 0027_mail_backups
Revises: 0026_unfinished_installs
Create Date: 2026-12-26

Two new tables, and how often mail is backed up. A storage that is set already gets 6 hours.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0027_mail_backups"
down_revision: str | None = "0026_unfinished_installs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The app makes missing tables when it starts, so they may be there already.
    inspector = sa.inspect(op.get_bind())
    there = inspector.get_table_names()
    if "mail_every_hours" not in {c["name"] for c in inspector.get_columns("backup_storage")}:
        with op.batch_alter_table("backup_storage") as batch:
            batch.add_column(
                sa.Column("mail_every_hours", sa.Integer(), server_default="6", nullable=False)
            )
    if "backup_mailboxes" not in there:
        op.create_table(
            "backup_mailboxes",
            sa.Column("backup_id", sa.String(36), primary_key=True),
            sa.Column("address", sa.String(255), primary_key=True),
            sa.Column("domain", sa.String(255), nullable=False),
            sa.Column("tenant_id", sa.String(36), nullable=False),
            sa.Column("messages", sa.Integer(), nullable=False),
            sa.Column("bytes", sa.BigInteger(), nullable=False),
            sa.Column("quota_bytes", sa.BigInteger(), nullable=False),
        )
        op.create_index("ix_backup_mailboxes_address", "backup_mailboxes", ["address"])
        op.create_index("ix_backup_mailboxes_domain", "backup_mailboxes", ["domain"])
    if "mailbox_restores" not in there:
        op.create_table(
            "mailbox_restores",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("backup_id", sa.String(36), nullable=False),
            sa.Column("tenant_id", sa.String(36), nullable=False),
            sa.Column("address", sa.String(255), nullable=False),
            sa.Column("folder", sa.String(100), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("error", sa.String(500), nullable=False),
            sa.Column("messages", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_mailbox_restores_address", "mailbox_restores", ["address"])
        op.create_index("ix_mailbox_restores_status", "mailbox_restores", ["status"])


def downgrade() -> None:
    op.drop_table("mailbox_restores")
    op.drop_table("backup_mailboxes")
    with op.batch_alter_table("backup_storage") as batch:
        batch.drop_column("mail_every_hours")
