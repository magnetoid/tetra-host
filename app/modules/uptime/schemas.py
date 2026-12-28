"""What `/api/v1/account/monitors` takes and answers."""

from pydantic import BaseModel


class UptimeMonitorSummary(BaseModel):
    """A tenant HTTP uptime monitor and its latest probe result."""

    id: str
    name: str
    url: str
    enabled: bool = True
    status: str = "unknown"  # unknown | up | down
    last_checked_at: str = ""
    last_latency_ms: int = 0
    last_detail: str = ""
    created_at: str
    project: str = ""  # its project's address, empty for none


class CreateUptimeMonitorRequest(BaseModel):
    name: str
    url: str
    project: str = ""
