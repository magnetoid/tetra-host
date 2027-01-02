from datetime import datetime
from uuid import uuid4

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, String, Text, false, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.times import utc_now

ROLE_PLATFORM_ADMIN = "platform_admin"
ROLE_OWNER = "owner"

# What a person can reach in their account: everything, or the projects in ``project_access``.
# Only members are ever limited.
REACH_ALL = "all"
REACH_CHOSEN = "chosen"


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    role: Mapped[str] = mapped_column(String(20), default=ROLE_OWNER, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A small picture as a data: address (app/services/photos.py), empty for none.
    photo: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)

    # --- Optional TOTP two-factor auth (opt-in; disabled leaves login unchanged) ---
    # `totp_secret` holds a pending secret after setup and the active secret once
    # enabled; enforcement keys off `totp_enabled` only. `totp_backup_codes` is a
    # JSON array of sha256-hashed one-time recovery codes.
    totp_secret: Mapped[str | None] = mapped_column(String(64))
    # server_default so raw-SQL / legacy-migration inserts (which don't apply the
    # ORM-side default) still satisfy NOT NULL — matches migration 0003.
    totp_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    totp_backup_codes: Mapped[str | None] = mapped_column(Text)
    # The time step of the last code that was accepted. That one and older ones don't work again.
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    # False for people who sign in through their company's sign-in only: they get no link for a new password.
    has_password: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)

    reach: Mapped[str] = mapped_column(String(10), default=REACH_ALL, server_default=REACH_ALL, nullable=False)
    # A member with everything who may also change the account's mail.
    looks_after_mail: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )

    tenant = relationship("Tenant", back_populates="admins")
