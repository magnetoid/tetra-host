"""AI apps that connect by signing in

Revision ID: 0028_ai_app_sign_in
Revises: 0027_mail_backups
Create Date: 2026-12-26

Two new tables, and which app a connection belongs to. A key made by hand has none.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0028_ai_app_sign_in"
down_revision: str | None = "0027_mail_backups"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The app makes missing tables when it starts, so they may be there already.
    inspector = sa.inspect(op.get_bind())
    there = inspector.get_table_names()
    if "client_id" not in {c["name"] for c in inspector.get_columns("api_tokens")}:
        with op.batch_alter_table("api_tokens") as batch:
            batch.add_column(sa.Column("client_id", sa.String(500), server_default="", nullable=False))
    if "ai_app_codes" not in there:
        op.create_table(
            "ai_app_codes",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("code_hash", sa.String(64), nullable=False),
            sa.Column("connection_id", sa.String(36), nullable=False),
            sa.Column("redirect_uri", sa.String(2000), nullable=False),
            sa.Column("challenge", sa.String(128), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_ai_app_codes_code_hash", "ai_app_codes", ["code_hash"], unique=True)
        op.create_index("ix_ai_app_codes_connection_id", "ai_app_codes", ["connection_id"])
    if "ai_app_tokens" not in there:
        op.create_table(
            "ai_app_tokens",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("connection_id", sa.String(36), nullable=False),
            sa.Column("kind", sa.String(10), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("came_from", sa.String(36), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("replaced", sa.Boolean(), nullable=False),
        )
        op.create_index("ix_ai_app_tokens_token_hash", "ai_app_tokens", ["token_hash"], unique=True)
        op.create_index("ix_ai_app_tokens_connection_id", "ai_app_tokens", ["connection_id"])
        op.create_index("ix_ai_app_tokens_came_from", "ai_app_tokens", ["came_from"])


def downgrade() -> None:
    op.drop_table("ai_app_tokens")
    op.drop_table("ai_app_codes")
    with op.batch_alter_table("api_tokens") as batch:
        batch.drop_column("client_id")
