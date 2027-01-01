from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.times import utc_now

RESOURCE_TYPE_MAIL_DOMAIN = "mail_domain"
RESOURCE_TYPE_MAILBOX = "mailbox"
RESOURCE_TYPE_DNS_ZONE = "dns_zone"
RESOURCE_TYPE_DNS_RECORD = "dns_record"
RESOURCE_TYPE_DATABASE = "database"
RESOURCE_TYPE_APP = "app"
RESOURCE_TYPE_CLOUDFLARE_SERVICE = "cloudflare_service"  # a resold CF plan/add-on on a tenant zone
RESOURCE_TYPE_AI_KEY = "ai_key"  # a resold OpenRouter runtime key provisioned for a tenant
RESOURCE_TYPE_BUCKET = "bucket"  # a resold Cloudflare R2 object-storage bucket for a tenant

PROVIDER_MAILCOW = "mailcow"
PROVIDER_CLOUDFLARE = "cloudflare"
PROVIDER_DOCKER = "docker"
PROVIDER_HETZNER = "hetzner"
PROVIDER_OPENROUTER = "openrouter"
PROVIDER_PANEL = "panel"  # made by the panel itself, such as its own AI keys


class TenantResource(Base):
    __tablename__ = "tenant_resources"
    __table_args__ = (
        Index(
            "ix_tenant_resources_lookup",
            "tenant_id",
            "provider",
            "resource_type",
            "external_id",
            unique=False,
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), index=True)
    provider: Mapped[str] = mapped_column(String(50), index=True)
    resource_type: Mapped[str] = mapped_column(String(50), index=True)
    external_id: Mapped[str] = mapped_column(String(255), index=True)
    display_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    # The project a bucket, an AI key or a mail domain belongs to; None for the team's own and older ones.
    project_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    cpu_millicores: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    mem_mb: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    disk_mb: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    tenant = relationship("Tenant")
