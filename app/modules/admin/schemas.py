"""What `/api/v1/admin` and `/audit` answer."""

from pydantic import BaseModel

from app.api.answers import AdminSummary, ProviderSummary, TenantSummary


class AdminResponse(BaseModel):
    admins: list[AdminSummary]
    providers: list[ProviderSummary]


class TenantStatusCounts(BaseModel):
    """Tenant counts bucketed by lifecycle status, plus the grand total."""

    active: int = 0
    pending: int = 0
    suspended: int = 0
    rejected: int = 0
    total: int = 0


class PlatformTotals(BaseModel):
    """Cross-tenant headline counts for the platform operator."""

    tenants: int = 0
    admins: int = 0
    apps: int = 0
    databases: int = 0
    plans: int = 0


class PlatformResourceUsage(BaseModel):
    """Sum of committed resource allocations across every tenant resource."""

    cpu_millicores: int = 0
    mem_mb: int = 0
    disk_mb: int = 0


class PlatformRevenue(BaseModel):
    """Reseller revenue rolled up from the charge ledger (all-time + last 30 days)."""

    resale_total_usd: float = 0.0
    margin_total_usd: float = 0.0
    resale_30d_usd: float = 0.0
    charges: int = 0


class PlatformAiSummary(BaseModel):
    """AI gateway money at a glance across all tenants."""

    credit_float_usd: float = 0.0  # sum of all tenants' prepaid balances (liability)
    spend_30d_usd: float = 0.0
    requests_30d: int = 0


class AuditEventSummary(BaseModel):
    actor_email: str
    action: str
    target: str
    details: str = ""
    created_at: str = ""
    # The name of the team it belongs to. Empty when it has none, or when the team is gone.
    team: str = ""
    # The AI app that did it for the person. Empty when they did it themselves.
    through: str = ""


class AuditLogResponse(BaseModel):
    """A filtered, paginated page of platform audit events (platform-admin only)."""

    events: list[AuditEventSummary]
    total: int
    limit: int
    offset: int


class PlatformOverview(BaseModel):
    """Aggregate platform state for the super-admin command center.

    Platform-admin only. Composes counts, committed resource allocation, the
    pending-approval queue, and the most recent audit events into one payload so
    the console renders without fanning out N requests.
    """

    tenant_status: TenantStatusCounts
    totals: PlatformTotals
    committed_resources: PlatformResourceUsage
    revenue: PlatformRevenue = PlatformRevenue()
    ai: PlatformAiSummary = PlatformAiSummary()
    pending_tenants: list[TenantSummary] = []
    recent_events: list[AuditEventSummary] = []
