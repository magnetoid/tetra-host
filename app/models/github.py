"""The plugin "GitHub": the panel's own GitHub App, who connected what, and which app reads which
repository. GitHub's numbers identify things here, because names there change hands."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.times import utc_now

THE_APP = "panel"
TRIP_SETUP, TRIP_CONNECT = "setup", "connect"


def _id() -> str:
    return str(uuid4())


class GitHubAppSetup(Base):
    """The GitHub App that a platform admin registered for this panel. One row."""

    __tablename__ = "github_app"

    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=THE_APP)
    app_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    owner: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    client_id: Mapped[str] = mapped_column(String(100), nullable=False)
    # Encrypted with app/services/secrets.py. The private key opens every connected repository.
    client_secret_enc: Mapped[str] = mapped_column(Text, nullable=False)
    webhook_secret_enc: Mapped[str] = mapped_column(Text, nullable=False)
    private_key_enc: Mapped[str] = mapped_column(Text, nullable=False)
    # What GitHub was told, to see when the panel has moved since.
    base_url: Mapped[str] = mapped_column(String(255), nullable=False)
    console_url: Mapped[str] = mapped_column(String(255), nullable=False)
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    heard_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # GitHub no longer takes the key.
    broken: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class GitHubTrip(Base):
    """Somebody is at GitHub and will come back. Good once, for ten minutes, and only for the
    person, team and sign-in that started it."""

    __tablename__ = "github_trips"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    person_id: Mapped[str] = mapped_column(String(36), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    sign_in_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # For a setup: that the one that is there may go.
    replaces: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Encrypted (PKCE). Empty when GitHub makes the address of the sign-in itself.
    verifier_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    back_to: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GitHubConnection(Base):
    """A GitHub account that a team connected. Several teams can have the same one, each with the
    repositories that its own people administer."""

    __tablename__ = "github_connections"
    __table_args__ = (UniqueConstraint("tenant_id", "installation_id", name="uq_github_connections_once"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    installation_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    account: Mapped[str] = mapped_column(String(100), nullable=False)
    # Who connected it last: here, and by their name at GitHub.
    connected_by: Mapped[str] = mapped_column(String(255), nullable=False)
    github_login: Mapped[str] = mapped_column(String(100), nullable=False)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    # Repositories that weren't taken, because that person doesn't administer them.
    left_out: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    suspended: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class GitHubRepository(Base):
    """The proof that a team may read a repository: one of its people administers it at GitHub."""

    __tablename__ = "github_repositories"
    __table_args__ = (UniqueConstraint("tenant_id", "repository_id", name="uq_github_repositories_once"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    installation_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    # Only to be shown and searched.
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    private: Mapped[bool] = mapped_column(Boolean, nullable=False)
    default_branch: Mapped[str] = mapped_column(String(255), nullable=False)
    pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    proven_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class GitHubLink(Base):
    """This app is made from that repository. How it is reached says the proof, and without one the
    link opens nothing."""

    __tablename__ = "github_links"
    __table_args__ = (UniqueConstraint("tenant_id", "project", name="uq_github_links_app"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    project: Mapped[str] = mapped_column(String(120), nullable=False)
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    pushes: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Whoever can push a branch can read the app's variables in its preview.
    previews: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # The newest commit of its branch that the panel has acted on. Not the one that is live: after a
    # rollback that is an older one, and it should stay.
    head_seen: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # The deployment that has that commit, so that one which never came to it is noticed. Or "starting"
    # and "failed" (app/modules/github/hearing.py), or "" when nothing had to be deployed.
    carried_by: Mapped[str] = mapped_column(String(36), default="", nullable=False)
    # Whether that commit was tried again, which happens once.
    tried_again: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Why the last push did nothing, for people.
    note: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class GitHubDelivery(Base):
    """A push that an app took, so that the same one sent again does nothing."""

    __tablename__ = "github_deliveries"

    delivery_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project: Mapped[str] = mapped_column(String(120), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)
