"""What `/api/v1/dns` takes and answers."""

from pydantic import BaseModel

from app.api.answers import ProviderSummary


class DNSZoneSummary(BaseModel):
    id: str
    name: str
    status: str
    account_name: str
    paused: bool


class DNSRecordUse(BaseModel):
    """What a record is for. ``path`` is the console's page that manages it, or ""."""

    kind: str  # app | mail | proof
    label: str
    path: str = ""


class DNSRecordSummary(BaseModel):
    id: str
    type: str
    name: str
    content: str
    ttl: int
    proxied: bool | None = None
    priority: int | None = None
    # Null for a record the panel knows nothing about.
    use: DNSRecordUse | None = None


class DNSResponse(BaseModel):
    providers: list[ProviderSummary]
    selected_zone: str
    zones: list[DNSZoneSummary]
    records: list[DNSRecordSummary]


class DNSRecordCreateRequest(BaseModel):
    type: str
    name: str
    content: str
    ttl: int = 1
    proxied: bool = False
    priority: int | None = None


class DNSRecordSeen(BaseModel):
    """A record as the person saw it when they started to change it."""

    type: str
    name: str
    content: str
    ttl: int
    proxied: bool | None = None
    priority: int | None = None


class DNSRecordUpdateRequest(DNSRecordCreateRequest):
    # With it, a record that somebody else changed meanwhile is refused instead of overwritten.
    was: DNSRecordSeen | None = None


class ZoneSettings(BaseModel):
    ssl: str = ""
    always_use_https: str = ""
    development_mode: str = ""
    security_level: str = ""
    dnssec: str = ""


class ZoneSettingUpdateRequest(BaseModel):
    setting: str
    value: str


class DnssecUpdateRequest(BaseModel):
    status: str


class CachePurgeRequest(BaseModel):
    everything: bool = True
    files: list[str] = []


class ZoneAnalyticsPoint(BaseModel):
    date: str
    requests: int = 0
    bytes: int = 0
    cached_requests: int = 0
    threats: int = 0
    uniques: int = 0


class ZoneAnalyticsTotals(BaseModel):
    requests: int = 0
    bytes: int = 0
    cached_requests: int = 0
    threats: int = 0
    uniques: int = 0


class ZoneAnalytics(BaseModel):
    zone_id: str
    since: str = ""
    until: str = ""
    points: list[ZoneAnalyticsPoint] = []
    totals: ZoneAnalyticsTotals = ZoneAnalyticsTotals()


class DnsExportResponse(BaseModel):
    zone_id: str
    bind: str
    record_count: int = 0


class DnsImportRequest(BaseModel):
    bind: str


class CloudflareAccount(BaseModel):
    id: str
    name: str
    domains: int
    # Of those: somebody has it, or an app's address or a mail domain is in it. They stay when it is off.
    # None: the mail server doesn't answer, so it can't be told.
    in_use: int | None
    on: bool


class CloudflareAccounts(BaseModel):
    configured: bool
    accounts: list[CloudflareAccount]


class CloudflareAccountSwitch(BaseModel):
    on: bool
