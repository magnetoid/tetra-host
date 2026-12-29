"""What `/api/v1/deploys`, `/deploy-hooks` and `/previews` take and answer."""

from pydantic import BaseModel, Field


class GitDeployRequest(BaseModel):
    git_url: str
    ref: str = "main"
    name: str
    port: int = 3000
    environment_id: str | None = None


class DeployStartResponse(BaseModel):
    ok: bool = True
    deployment_id: str
    status: str = "queued"


class DeploymentStatus(BaseModel):
    id: str
    project: str
    status: str
    source: str = "git"  # deployment origin — "git" | "app" (marketplace) on the Tetra engine
    git_url: str = ""
    ref: str = "main"
    builder: str = ""
    image: str = ""
    commit: str = ""
    port: int = 0
    domain: str = ""
    log: str = ""
    error: str = ""
    created_at: str = ""
    kind: str = "deployment"  # deployment | rollback | made_live (from a preview)
    commit_message: str = ""
    commit_author: str = ""
    started_by: str = ""  # who asked for it in the panel; empty for a push
    steps: list[dict[str, str | float | None]] = Field(default_factory=list)
    live_at: str = ""  # when visitors started seeing it


class AppEnvVarRequest(BaseModel):
    key: str
    value: str
    is_secret: bool = False
    is_build_time: bool = False


class AppEnvVarSummary(BaseModel):
    key: str
    value: str  # masked ("••••••") when is_secret
    is_secret: bool = False
    is_build_time: bool = False
    # Service references in the value ("shop-db.url"), filled in at deploy time.
    references: list[str] = Field(default_factory=list)


class EnvWaitingOut(BaseModel):
    """Whether the app runs with other variables than those that are saved. ``waiting`` is null when
    nobody knows. ``applies`` is the commit to deploy to apply them without newer code, empty when
    there is none. ``unreadable`` are those to enter again."""

    waiting: bool | None
    applies: str
    unreadable: list[str]


class ServiceReferenceTarget(BaseModel):
    """A service in the app's environment whose details a variable can reference as
    ``${{service.field}}``."""

    service: str
    kind: str
    engine: str
    fields: list[str]


class AppMount(BaseModel):
    service: str = ""
    type: str = ""  # "volume" | "bind" | "tmpfs"
    name: str = ""  # volume name; empty for bind/tmpfs mounts (host paths are never exposed)
    destination: str = ""
    read_only: bool = False


class DeployHookRequest(BaseModel):
    project: str = Field(min_length=1, max_length=120)
    git_url: str
    ref: str = "main"
    port: int = 3000
    previews: bool = True  # branch pushes get preview environments (Vercel parity)


class DeployHookSummary(BaseModel):
    id: str
    project: str
    git_url: str = ""
    ref: str = "main"
    port: int = 3000
    enabled: bool = True
    previews: bool = True


class BuildDiagnosis(BaseModel):
    """AI/heuristic diagnosis of a deployment's build outcome (``tetra ai explain``)."""

    deployment_id: str
    status: str
    summary: str
    category: str
    likely_causes: list[str] = []
    suggested_fixes: list[str] = []
    confidence: str  # low | medium | high
    source: str  # heuristic | ai


class PreviewSummary(BaseModel):
    """A live per-branch preview environment (its own stack + subdomain)."""

    id: str
    project: str
    branch: str
    preview_project: str
    domain: str = ""
    last_deployment_id: str = ""


class DeployHookCreated(BaseModel):
    id: str
    project: str
    url: str
    secret: str  # shown once — paste into GitHub's webhook secret
    ref: str = "main"
