"""What `/api/v1/billing` and `/usage` take and answer."""

from pydantic import BaseModel, Field


class UsageResponse(BaseModel):
    """Per-tenant quota usage vs plan limits.

    Only ``apps`` is enforced (quota_exceeded raised on install).
    cpu/mem/disk/domains are advisory — surfaced for visibility but not blocked.
    """

    plan_key: str = ""
    plan_name: str = ""
    apps_used: int
    apps_limit: int
    cpu_millicores_used: int
    cpu_millicores_limit: int
    mem_mb_used: int
    mem_mb_limit: int
    disk_mb_used: int
    disk_mb_limit: int
    domains_used: int
    domains_limit: int
    # None when the mail server didn't answer.
    mailboxes_used: int | None = None
    mailboxes_limit: int = 0
    mail_storage_mb_used: int | None = None
    mail_storage_mb_limit: int = 0
    # Dimensions that are actively enforced (block the action when exceeded).
    enforced: list[str] = ["apps"]


class CreditTransactionSummary(BaseModel):
    kind: str
    amount_usd: float
    reference: str = ""
    created_at: str = ""


class CreditBalanceResponse(BaseModel):
    balance_usd: float = 0.0
    transactions: list[CreditTransactionSummary] = []


class CreditTopupRequest(BaseModel):
    tenant_id: str
    amount_usd: float = Field(gt=0)


class TenantCreditOverview(BaseModel):
    tenant_id: str
    tenant_name: str = ""
    # Names aren't unique.
    tenant_slug: str = ""
    balance_usd: float = 0.0
    spend_30d_usd: float = 0.0
    requests_30d: int = 0


class PricingRuleSummary(BaseModel):
    offering_key: str
    provider: str = ""
    cost_shape: str = "recurring"
    wholesale_cost_cents: int = 0
    unit: str = ""
    rule: str = "markup_percent"
    rule_value: float = 0.0
    resale_price_cents: int = 0


class PricingRuleRequest(BaseModel):
    provider: str = ""
    cost_shape: str = "recurring"
    wholesale_cost_cents: int = 0
    unit: str = ""
    rule: str = "markup_percent"
    rule_value: float = 0.0


class PriceQuote(BaseModel):
    offering_key: str
    wholesale_cost_cents: int
    resale_price_cents: int
    margin_cents: int
    rule: str
    rule_value: float


class ResellerChargeSummary(BaseModel):
    id: str
    tenant_id: str
    offering_key: str
    provider: str = ""
    wholesale_cost_cents: int
    resale_price_cents: int
    margin_cents: int
    status: str
    created_at: str = ""
