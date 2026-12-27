from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.deployment import utc_now

WAITING, IN_USE = "waiting", "in_use"


class DeployKey(Base):
    """The key with which a team reads one private repository (``app/services/deploy_keys.py``).

    A new key waits beside the one in use until a check passes with it, so deploys go on while
    somebody pastes it at the Git host.
    """

    __tablename__ = "deploy_keys"
    __table_args__ = (UniqueConstraint("tenant_id", "repository", "state", name="uq_deploy_keys_one_of_each"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # ``Repository.key``: the same for every way to write its address, with ssh:// and the user, so it
    # may be a little longer than the 500 letters that may be typed.
    repository: Mapped[str] = mapped_column(String(510), nullable=False)
    state: Mapped[str] = mapped_column(String(10), default=WAITING, nullable=False)
    # "type key", as it is pasted at the Git host.
    public_key: Mapped[str] = mapped_column(String(200), nullable=False)
    # Encrypted (``app/services/secrets.py``). Never in an answer, a log or the audit log.
    private_key: Mapped[str] = mapped_column(Text, nullable=False)
    # Who the host proved to be at the first check, and must be from then on. Empty for the hosts
    # whose identity comes with the panel.
    host_key: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Who it says it is now, until an owner says that this is right.
    offered_host_key: Mapped[str] = mapped_column(Text, default="", nullable=False)
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
