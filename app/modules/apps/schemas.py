"""What `/api/v1/apps` takes and answers."""

from pydantic import BaseModel


class AppTemplateSummary(BaseModel):
    slug: str
    name: str
    description: str = ""
    category: str = ""
    tags: list[str] = []
    logo: str = ""
    port: str = ""


class InstalledAppSummary(BaseModel):
    project: str
    name: str
    template: str = ""
    status: str = "unknown"
    domain: str = ""


class AppInstallRequest(BaseModel):
    slug: str
    name: str | None = None
    domain: str | None = None
    # Record the new service in this environment (team → project → environment, ADR 0019).
    environment_id: str | None = None


class AppActionResponse(BaseModel):
    ok: bool = True
    message: str
    project: str = ""
    domain: str = ""


class AppComputeSample(BaseModel):
    name: str
    cpu_percent: float = 0.0
    mem_used_mb: float = 0.0
    mem_limit_mb: float = 0.0
    mem_percent: float = 0.0
    net_rx_mb: float = 0.0
    net_tx_mb: float = 0.0
    pids: int = 0


class AppComputeResponse(BaseModel):
    project: str
    samples: list[AppComputeSample] = []
    cpu_percent: float = 0.0  # summed across the app's containers
    mem_used_mb: float = 0.0
