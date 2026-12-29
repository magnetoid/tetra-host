"""Which variables a deployment got, as hashes.

Revision ID: 0033_variables_seen
Revises: 0032_app_volumes
"""

import sqlalchemy as sa

from alembic import op

revision = "0033_variables_seen"
down_revision = "0032_app_volumes"
branch_labels = None
depends_on = None


def _there() -> bool:
    return "variables_seen" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("deployments")}


def upgrade() -> None:
    # A new database gets its tables from the models before it is stamped.
    if not _there():
        op.add_column("deployments", sa.Column("variables_seen", sa.JSON(), nullable=True))


def downgrade() -> None:
    if _there():
        with op.batch_alter_table("deployments") as batch:
            batch.drop_column("variables_seen")
