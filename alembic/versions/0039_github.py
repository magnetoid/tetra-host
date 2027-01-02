"""Connecting GitHub: the panel's GitHub App, connections, repositories and the apps made from them.

Revision ID: 0039_github
Revises: 0035_popular_repos
"""

import sqlalchemy as sa

from alembic import op

revision = "0039_github"
down_revision = "0035_popular_repos"
branch_labels = None
depends_on = None


def _time(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    # A new SQLite file gets its tables from the models before it is stamped.
    if "github_app" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "github_app",
        sa.Column("id", sa.String(20), primary_key=True),
        sa.Column("app_id", sa.BigInteger(), nullable=False),
        sa.Column("slug", sa.String(100), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("owner", sa.String(100), nullable=False),
        sa.Column("client_id", sa.String(100), nullable=False),
        sa.Column("client_secret_enc", sa.Text(), nullable=False),
        sa.Column("webhook_secret_enc", sa.Text(), nullable=False),
        sa.Column("private_key_enc", sa.Text(), nullable=False),
        sa.Column("base_url", sa.String(255), nullable=False),
        sa.Column("console_url", sa.String(255), nullable=False),
        _time("made_at"),
        _time("heard_at", nullable=True),
        sa.Column("broken", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "github_trips",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("state_hash", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("person_id", sa.String(36), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("sign_in_hash", sa.String(64), nullable=False),
        sa.Column("replaces", sa.Boolean(), nullable=False),
        sa.Column("verifier_enc", sa.Text(), nullable=False),
        sa.Column("back_to", sa.String(500), nullable=False),
        _time("expires_at"),
        _time("used_at", nullable=True),
        sa.UniqueConstraint("state_hash"),
    )
    op.create_table(
        "github_connections",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("installation_id", sa.BigInteger(), nullable=False),
        sa.Column("account", sa.String(100), nullable=False),
        sa.Column("connected_by", sa.String(255), nullable=False),
        sa.Column("github_login", sa.String(100), nullable=False),
        _time("connected_at"),
        sa.Column("left_out", sa.Integer(), nullable=False),
        sa.Column("suspended", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("tenant_id", "installation_id", name="uq_github_connections_once"),
    )
    op.create_index("ix_github_connections_tenant_id", "github_connections", ["tenant_id"])
    op.create_index("ix_github_connections_installation_id", "github_connections", ["installation_id"])
    op.create_table(
        "github_repositories",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("installation_id", sa.BigInteger(), nullable=False),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("private", sa.Boolean(), nullable=False),
        sa.Column("default_branch", sa.String(255), nullable=False),
        _time("pushed_at", nullable=True),
        _time("proven_at"),
        sa.UniqueConstraint("tenant_id", "repository_id", name="uq_github_repositories_once"),
    )
    op.create_index("ix_github_repositories_tenant_id", "github_repositories", ["tenant_id"])
    op.create_index("ix_github_repositories_installation_id", "github_repositories", ["installation_id"])
    op.create_index("ix_github_repositories_repository_id", "github_repositories", ["repository_id"])
    op.create_table(
        "github_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("project", sa.String(120), nullable=False),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("pushes", sa.Boolean(), nullable=False),
        sa.Column("previews", sa.Boolean(), nullable=False),
        sa.Column("head_seen", sa.String(64), nullable=False),
        sa.Column("carried_by", sa.String(36), nullable=False),
        sa.Column("tried_again", sa.Boolean(), nullable=False),
        sa.Column("note", sa.String(300), nullable=False),
        _time("made_at"),
        sa.UniqueConstraint("tenant_id", "project", name="uq_github_links_app"),
    )
    op.create_index("ix_github_links_repository_id", "github_links", ["repository_id"])
    op.create_table(
        "github_deliveries",
        sa.Column("delivery_id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(36), primary_key=True),
        sa.Column("project", sa.String(120), primary_key=True),
        _time("at"),
    )
    op.create_index("ix_github_deliveries_at", "github_deliveries", ["at"])


def downgrade() -> None:
    for table in (
        "github_deliveries", "github_links", "github_repositories", "github_connections", "github_trips", "github_app",
    ):
        op.drop_table(table)
