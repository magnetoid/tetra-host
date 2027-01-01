"""The key that AI models are asked with, and which models are on.

Revision ID: 0037_ai_models
Revises: 0035_popular_repos
"""

import sqlalchemy as sa

from alembic import op

revision = "0037_ai_models"
down_revision = "0035_popular_repos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new SQLite file gets its tables from the models before it is stamped.
    there = sa.inspect(op.get_bind()).get_table_names()
    if "ai_source" not in there:
        op.create_table(
            "ai_source",
            sa.Column("id", sa.String(20), primary_key=True),
            sa.Column("key_enc", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    if "ai_models_on" not in there:
        op.create_table(
            "ai_models_on",
            sa.Column("model_id", sa.String(200), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("ai_models_on")
    op.drop_table("ai_source")
