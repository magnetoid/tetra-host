"""What `/api/v1/apps/{project}/analytics` answers."""

from pydantic import BaseModel, Field


class AnalyticsSummary(BaseModel):
    """``requests`` are all that was served, ``robots`` those of them from robots, ``failed`` those
    answered with 500 or above."""

    requests: int = 0
    robots: int = 0
    failed: int = 0
    bytes: int = 0
    pageviews: int = 0
    visitors: int = 0
    visits: int = 0
    bounce_rate: int = 0
    avg_seconds: int = 0


class AnalyticsSeriesPoint(BaseModel):
    date: str
    requests: int = 0
    pageviews: int = 0
    sessions: int = 0


class AnalyticsMetric(BaseModel):
    label: str
    count: int = 0


class ProjectAnalytics(BaseModel):
    """What an app served and who visited. ``configured`` and ``ready`` are always true: the panel
    counts by itself. ``counted`` is whether the router ever wrote down a request for it."""

    configured: bool = False
    ready: bool = False
    period: str = "7d"
    reason: str = ""
    counted: bool = False
    summary: AnalyticsSummary = Field(default_factory=AnalyticsSummary)
    series: list[AnalyticsSeriesPoint] = []
    top_pages: list[AnalyticsMetric] = []
    top_referrers: list[AnalyticsMetric] = []
