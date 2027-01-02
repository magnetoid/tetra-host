"""Who attacked which app.

Revision ID: 0036_attacks
Revises: 0035_popular_repos
"""

import sqlalchemy as sa

from alembic import op

revision = "0036_attacks"
down_revision = "0035_popular_repos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new SQLite file gets its tables from the models before it is stamped.
    if "attacks" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "attack_watch",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("wanted", sa.Boolean(), nullable=False),
        sa.Column("runs", sa.String(64), nullable=False),
        sa.Column("password_enc", sa.Text(), nullable=False),
        sa.Column("feed_key_enc", sa.Text(), nullable=False),
        sa.Column("read_to", sa.String(40), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("wanted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("problem", sa.String(300), nullable=False),
        sa.Column("told", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "attacks",
        sa.Column(
            "id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True
        ),
        sa.Column("ref", sa.String(80), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(120), nullable=False),
        sa.Column("address", sa.String(45), nullable=False),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("project", sa.String(120), nullable=False),
        sa.Column("requests", sa.Integer(), nullable=False),
        sa.Column("asked", sa.Text(), nullable=False),
        sa.Column("began_at", sa.BigInteger(), nullable=False),
        sa.Column("at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("ref", "host", name="uq_attacks_ref_host"),
    )
    op.create_index("ix_attacks_tenant_at", "attacks", ["tenant_id", "at"])
    op.create_index("ix_attacks_at", "attacks", ["at"])
    op.create_index("ix_attacks_address", "attacks", ["address"])
    op.create_table(
        "attack_notices",
        sa.Column("project", sa.String(120), primary_key=True),
        sa.Column("at", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("attack_notices")
    op.drop_table("attacks")
    op.drop_table("attack_watch")
