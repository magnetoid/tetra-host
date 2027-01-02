"""What `/api/v1/apps` takes and answers."""

from datetime import datetime

from pydantic import BaseModel, model_validator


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
    # Or make a project of this name for it. It goes into that project's production.
    new_project: str | None = None
    # False: answer as soon as it has begun. The deployment in the answer says how it goes.
    wait: bool = True

    @model_validator(mode="after")
    def _one_place(self) -> "AppInstallRequest":
        if self.new_project is not None and self.environment_id:
            raise ValueError("Choose an environment or a new project, not both.")
        return self


class AppActionResponse(BaseModel):
    ok: bool = True
    message: str
    project: str = ""
    domain: str = ""


class AppInstallResponse(AppActionResponse):
    # The project that was made for it, by its address.
    placed_in: str = ""
    # Its steps and its log, in `/api/v1/deploys/{deployment_id}`.
    deployment_id: str = ""
    # Where it went, to try again there.
    environment_id: str = ""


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


class MarketplaceEntry(BaseModel):
    """One app, whatever number of kinds it comes in."""

    id: str
    name: str
    description: str = ""
    category: str
    tags: list[str] = []
    # A file name under the console's /catalog/logos/, or "".
    logo: str = ""
    popular: bool = False


class MarketplaceList(BaseModel):
    categories: list[str]
    apps: list[MarketplaceEntry]


class AppPart(BaseModel):
    name: str
    image: str
    # Empty when it's whatever is newest on the day of the installation.
    version: str = ""


class AppPort(BaseModel):
    """A port of the server that the app opens. ``server`` is null when Docker picks a free one."""

    server: int | None
    app: int
    protocol: str = "tcp"


class MarketplaceKind(BaseModel):
    """``slug`` is what `POST /apps/install` takes."""

    slug: str
    label: str = ""
    recommended: bool = False
    parts: list[AppPart]
    # The most that all parts together may take, by the team's plan.
    memory_mb: int
    ports: list[AppPort] = []


class MarketplaceApp(MarketplaceEntry):
    documentation: str = ""
    source: str
    kinds: list[MarketplaceKind]


class PopularApp(BaseModel):
    """A project on GitHub. Its name and description are written by its makers."""

    repo: str
    name: str
    description: str = ""
    stars: int
    # Stars of the last day. Null when that isn't known.
    gained: int | None = None
    # The app of the marketplace that it is, or null: then it can't be installed from here.
    app: str | None = None
    category: str = ""
    logo: str = ""


class PopularApps(BaseModel):
    # Null until the first count, which is made within an hour.
    counted_at: datetime | None = None
    # Who got the most stars in the last day. Empty until the second count.
    today: list[PopularApp] = []
    top: list[PopularApp] = []
    # Only platform admins see what is hidden.
    hidden: list[str] = []


class HideRequest(BaseModel):
    repo: str
    hidden: bool
