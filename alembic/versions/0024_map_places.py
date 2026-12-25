"""where the cards of a project's map are

Revision ID: 0024_map_places
Revises: 0023_totp_last_step
Create Date: 2026-12-25

One new table. Nothing that exists is changed.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0024_map_places"
down_revision: str | None = "0023_totp_last_step"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The app makes missing tables when it starts, so it may be there already.
    if "map_places" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "map_places",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("environment_id", sa.String(36), nullable=False, index=True),
        sa.Column("card", sa.String(200), nullable=False),
        sa.Column("x", sa.Integer(), nullable=False),
        sa.Column("y", sa.Integer(), nullable=False),
        sa.UniqueConstraint("environment_id", "card", name="uq_map_places_environment_card"),
    )


def downgrade() -> None:
    op.drop_table("map_places")
