"""the panel sends email: its setup, its outbox, and links for a new password

Revision ID: 0030_panel_email
Revises: 0027_mail_backups
Create Date: 2026-12-27

Three new tables and one column. 0028 and 0029 belong to work that isn't merged yet: whoever merges
one of them after this points its ``down_revision`` here, or this one at it.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0030_panel_email"
down_revision: str | None = "0027_mail_backups"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("panel_mail", "outgoing_mail", "password_resets")


def _when(name: str, **more) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **more)


def upgrade() -> None:
    # The app makes missing tables when it starts, so they may be there already.
    inspector = sa.inspect(op.get_bind())
    there = inspector.get_table_names()
    if "panel_mail" not in there:
        op.create_table(
            "panel_mail",
            sa.Column("id", sa.String(20), primary_key=True),
            sa.Column("host", sa.String(255), nullable=False, server_default=""),
            sa.Column("port", sa.Integer(), nullable=False, server_default="587"),
            sa.Column("security", sa.String(10), nullable=False, server_default="starttls"),
            sa.Column("username", sa.String(255), nullable=False, server_default=""),
            sa.Column("password_enc", sa.Text(), nullable=False, server_default=""),
            sa.Column("from_address", sa.String(255), nullable=False, server_default=""),
            sa.Column("from_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("reply_to", sa.String(255), nullable=False, server_default=""),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            _when("updated_at", nullable=False),
        )
    if "outgoing_mail" not in there:
        op.create_table(
            "outgoing_mail",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(36), nullable=True, index=True),
            sa.Column("to_address", sa.String(255), nullable=False),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("subject", sa.String(255), nullable=False),
            sa.Column("body_enc", sa.Text(), nullable=False, server_default=""),
            sa.Column("status", sa.String(10), nullable=False, server_default="queued", index=True),
            sa.Column("tries", sa.Integer(), nullable=False, server_default="0"),
            _when("next_try_at", nullable=False),
            _when("give_up_at", nullable=False),
            sa.Column("last_error", sa.String(300), nullable=False, server_default=""),
            _when("created_at", nullable=False, index=True),
            _when("sent_at", nullable=True),
        )
    if "password_resets" not in there:
        op.create_table(
            "password_resets",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("admin_id", sa.String(36), nullable=False, index=True),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            _when("expires_at", nullable=False),
            _when("used_at", nullable=True),
            _when("created_at", nullable=False),
        )
    if "has_password" not in {c["name"] for c in inspector.get_columns("admin_users")}:
        with op.batch_alter_table("admin_users") as batch:
            batch.add_column(sa.Column("has_password", sa.Boolean(), nullable=False, server_default=sa.true()))
        # People whom their company's sign-in made were given a password that nobody knows. Which
        # ones they were isn't on record, so: members and admins, not owners, of teams that use it.
        if "tenant_sso_configs" in there:
            op.execute(
                sa.text(
                    "UPDATE admin_users SET has_password = :no WHERE role IN ('admin', 'member') AND tenant_id IN "
                    "(SELECT tenant_id FROM tenant_sso_configs WHERE enabled = :yes)"
                ).bindparams(sa.bindparam("no", False, sa.Boolean()), sa.bindparam("yes", True, sa.Boolean()))
            )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    there = inspector.get_table_names()
    for table in _TABLES:
        if table in there:
            op.drop_table(table)
    if "has_password" in {c["name"] for c in inspector.get_columns("admin_users")}:
        with op.batch_alter_table("admin_users") as batch:
            batch.drop_column("has_password")
