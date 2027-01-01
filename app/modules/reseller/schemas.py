"""What `/api/v1/cloudflare`, `/ai` and `/storage` take and answer."""

from pydantic import BaseModel, Field


class ResellableServiceSummary(BaseModel):
    key: str
    name: str
    category: str  # plan | security | performance | developer
    activation: str  # plan | toggle | addon
    rate_plan: str = ""
    description: str = ""


class CloudflarePlanSummary(BaseModel):
    id: str = ""
    name: str = ""
    price: float = 0.0
    currency: str = ""
    frequency: str = ""
    can_subscribe: bool = False
    is_subscribed: bool = False


class ZoneSubscriptionSummary(BaseModel):
    id: str = ""
    state: str = ""
    price: float = 0.0
    currency: str = ""
    frequency: str = ""
    rate_plan_id: str = ""


class AddonZoneSummary(BaseModel):
    id: str
    name: str
    plan: str = ""  # the plan's name, empty for the free plan
    price: float = 0.0
    currency: str = ""
    frequency: str = ""
    services: list[str] = []  # keys of the services turned on, from the catalog


class AddonZonesResponse(BaseModel):
    configured: bool  # Cloudflare is set up on the platform
    can_buy: bool  # plans and paid services can be turned on from here
    zones: list[AddonZoneSummary]


class PlanActivateRequest(BaseModel):
    rate_plan_id: str
    frequency: str = "monthly"


class ServiceActivateResponse(BaseModel):
    service: str
    note: str
    state: str = ""


class AiModelSummary(BaseModel):
    id: str = ""
    name: str = ""
    context_length: int = 0
    prompt_price: str = ""
    completion_price: str = ""


class AiKeySummary(BaseModel):
    hash: str = ""
    label: str = ""
    name: str = ""
    limit: float | None = None
    usage: float = 0.0  # since the key was made
    usage_monthly: float | None = None  # this month, when OpenRouter says
    unknown: bool = False  # OpenRouter didn't answer for it
    disabled: bool = False
    project: str = ""  # its project's address, empty for none


class AiKeyProvisionRequest(BaseModel):
    label: str
    limit: float | None = None
    limit_reset: str = "monthly"
    project: str = ""


class AiKeyCreated(BaseModel):
    # Where apps use it. Empty for a key of OpenRouter itself.
    address: str = ""
    key: str  # the runtime-key secret — surfaced ONCE, never stored
    hash: str
    label: str
    limit: float | None = None


class AiKeyUpdateRequest(BaseModel):
    limit: float | None = None
    disabled: bool | None = None


class AiStatusResponse(BaseModel):
    mode: str  # "gateway" (Model A) | "keys" (Model B) | "disabled"
    configured: bool = False
    platform_credit_usd: float = 0.0  # shared-key remaining balance (gateway mode)
    platform_used_usd: float = 0.0


class AiChatRequest(BaseModel):
    model: str
    messages: list[dict]
    max_tokens: int | None = None
    temperature: float | None = None


class AiChatUsage(BaseModel):
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    billed_usd: float = 0.0
    request_id: str = ""


class AiChatResponse(BaseModel):
    completion: dict
    usage: AiChatUsage
    balance_usd: float = 0.0


class AiUsageEventSummary(BaseModel):
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    billed_usd: float = 0.0
    created_at: str = ""


class AiUsageReport(BaseModel):
    total_billed_usd: float = 0.0
    total_cost_usd: float = 0.0
    total_requests: int = 0
    by_model: list[dict] = []  # [{model, requests, billed_usd}]
    events: list[AiUsageEventSummary] = []


class StorageStatusResponse(BaseModel):
    configured: bool = False
    can_issue_credentials: bool = False
    endpoint: str = ""


class BucketSummary(BaseModel):
    name: str
    display_name: str = ""
    endpoint: str = ""
    project: str = ""  # its project's address, empty for none


class BucketProvisionRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    project: str = ""


class BucketCreated(BaseModel):
    name: str
    endpoint: str = ""
    access_key_id: str = ""
    secret_access_key: str = ""  # S3 secret — surfaced ONCE, never stored
    credentials_issued: bool = False
