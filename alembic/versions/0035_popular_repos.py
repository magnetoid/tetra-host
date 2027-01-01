"""What is popular on GitHub.

Revision ID: 0035_popular_repos
Revises: 0034_analytics_sums
"""

import sqlalchemy as sa

from alembic import op

revision = "0035_popular_repos"
down_revision = "0034_analytics_sums"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new SQLite file gets its tables from the models before it is stamped.
    if "popular_repos" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "popular_repos",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("repo", sa.String(140), nullable=False),
        sa.Column("description", sa.String(300), nullable=False),
        sa.Column("stars", sa.Integer(), nullable=False),
        sa.Column("gained", sa.Integer(), nullable=True),
        sa.Column("counted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hidden", sa.Boolean(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("popular_repos")
