"""What `/api/v1/plans` takes and answers."""

from pydantic import BaseModel, Field


class TenantPlanRequest(BaseModel):
    plan_key: str = Field(min_length=1, max_length=64)
    # The team keeps what it has over the new limits, and can't add more.
    even_if_over: bool = False


class PlanSummary(BaseModel):
    id: str
    key: str
    name: str
    description: str = ""
    price_cents: int
    currency: str
    max_apps: int
    max_domains: int
    max_mailboxes: int = 0
    mail_storage_mb: int = 0
    cpu_millicores: int
    mem_mb: int
    disk_mb: int
    is_archived: bool
    # New teams start on it, so it can't be archived.
    is_default: bool = False
    sort_order: int


class PlanCreateRequest(BaseModel):
    key: str
    name: str
    description: str = ""
    price_cents: int = 0
    currency: str = "usd"
    max_apps: int
    max_domains: int
    max_mailboxes: int = Field(default=0, ge=0)
    mail_storage_mb: int = Field(default=0, ge=0)
    cpu_millicores: int
    mem_mb: int
    disk_mb: int
    sort_order: int = 0


class PlanUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    price_cents: int | None = None
    currency: str | None = None
    max_apps: int | None = None
    max_domains: int | None = None
    max_mailboxes: int | None = Field(default=None, ge=0)
    mail_storage_mb: int | None = Field(default=None, ge=0)
    cpu_millicores: int | None = None
    mem_mb: int | None = None
    disk_mb: int | None = None
    sort_order: int | None = None
