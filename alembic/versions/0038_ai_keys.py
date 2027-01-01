"""The panel's own AI keys, and the accounts that may use the models.

Revision ID: 0038_ai_keys
Revises: 0037_ai_models
"""

import sqlalchemy as sa

from alembic import op

revision = "0038_ai_keys"
down_revision = "0037_ai_models"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new SQLite file gets its tables from the models before it is stamped.
    look = sa.inspect(op.get_bind())
    there = look.get_table_names()
    if "ai_accounts" not in there:
        op.create_table(
            "ai_accounts",
            sa.Column("tenant_id", sa.String(36), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    if "ai_keys" not in there:
        op.create_table(
            "ai_keys",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(36), nullable=False),
            sa.Column("secret_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("ends_in", sa.String(4), nullable=False),
            sa.Column("limit_micro_usd", sa.BigInteger(), nullable=False),
            sa.Column("disabled", sa.Boolean(), nullable=False),
            sa.Column("month", sa.String(7), nullable=False),
            sa.Column("used_micro_usd", sa.BigInteger(), nullable=False),
            sa.Column("held_micro_usd", sa.BigInteger(), nullable=False),
            sa.Column("held_by", sa.String(32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_ai_keys_tenant_id", "ai_keys", ["tenant_id"])
    has = {c["name"] for c in look.get_columns("ai_usage_events")}
    if "key_id" not in has:
        op.add_column("ai_usage_events", sa.Column("key_id", sa.String(36), nullable=True))
        op.add_column("ai_usage_events", sa.Column("took_ms", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("ai_usage_events") as table:
        table.drop_column("took_ms")
        table.drop_column("key_id")
    op.drop_table("ai_keys")
    op.drop_table("ai_accounts")
