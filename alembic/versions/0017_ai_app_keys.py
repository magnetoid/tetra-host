"""keys of AI apps, and what a change was made through

Revision ID: 0017_ai_app_keys
Revises: 0016_admin_photo
Create Date: 2026-12-23

``api_tokens.kind`` says where a key works: ``api`` (all that exist) or ``mcp``.
``audit_events.through`` names the AI app that made a change for the person, empty for none.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017_ai_app_keys"
down_revision: str | None = "0016_admin_photo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = {
    "api_tokens": sa.Column("kind", sa.String(10), nullable=False, server_default="api"),
    "audit_events": sa.Column("through", sa.String(120), nullable=False, server_default=""),
}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table, column in _COLUMNS.items():
        if column.name not in {c["name"] for c in inspector.get_columns(table)}:
            with op.batch_alter_table(table) as batch:
                batch.add_column(column.copy())


def downgrade() -> None:
    # Without the column a key of an AI app would open the whole API.
    op.execute(sa.text("DELETE FROM api_tokens WHERE kind = 'mcp'"))
    for table, column in _COLUMNS.items():
        with op.batch_alter_table(table) as batch:
            batch.drop_column(column.name)
