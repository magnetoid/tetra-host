"""Cloudflare accounts that the panel doesn't use.

Revision ID: 0036_unused_cloudflare_accounts
Revises: 0035_popular_repos
"""

import sqlalchemy as sa

from alembic import op

revision = "0036_unused_cloudflare_accounts"
down_revision = "0035_popular_repos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new SQLite file gets its tables from the models before it is stamped.
    if "unused_cloudflare_accounts" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "unused_cloudflare_accounts",
        sa.Column("account_id", sa.String(64), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("unused_cloudflare_accounts")
