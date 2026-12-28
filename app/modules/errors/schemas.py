"""What `/api/v1/apps/{project}/errors` answers."""

from pydantic import BaseModel


class ErrorDiagnosis(BaseModel):
    """AI/heuristic diagnosis of a captured runtime error (``tetra ai explain-error``)."""

    issue_id: str
    title: str
    culprit: str = ""
    summary: str
    category: str
    likely_causes: list[str] = []
    suggested_fixes: list[str] = []
    confidence: str  # low | medium | high
    source: str  # heuristic | ai


class ErrorIssue(BaseModel):
    id: str
    title: str
    culprit: str = ""
    level: str = "error"
    count: int = 0
    user_count: int = 0
    last_seen: str = ""
    status: str = "unresolved"
    permalink: str = ""


class ProjectErrors(BaseModel):
    """Per-project error tracking (GlitchTip). ``configured`` reflects whether the
    platform has GlitchTip wired; ``ready`` whether this project's GlitchTip project
    is resolvable. ``dsn`` is the Sentry-SDK endpoint to add to the app."""

    configured: bool = False
    ready: bool = False
    reason: str = ""
    project_slug: str = ""
    dsn: str = ""
    issues: list[ErrorIssue] = []
