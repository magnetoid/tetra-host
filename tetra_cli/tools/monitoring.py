"""How apps are doing: visitors, usage, errors, uptime and alerts."""

from typing import Any
from urllib.parse import urlsplit

from tetra_cli.client import TetraError
from tetra_cli.tools.arguments import schema


def _without_addresses(channels: list[dict]) -> list[dict]:
    """Whoever knows a webhook's whole address can write to its channel."""
    return [
        {**{k: v for k, v in channel.items() if k != "url"},
         "host": urlsplit(channel.get("url") or "").hostname}
        for channel in channels
    ]


# What `by` is called, and what the panel calls it.
ANALYTICS_BY = {
    "page": "pages", "source": "sources", "country": "countries", "device": "devices", "robot": "robots",
    "failed": "failedAddresses",
}


def _by(client: Any, asked: dict) -> dict:
    if asked["by"] not in ANALYTICS_BY:
        raise TetraError(f"by: choose one of {', '.join(ANALYTICS_BY)}.")
    seen = client.analytics_report(app=asked.get("project") or "", period=asked.get("period") or "7d")
    part = ANALYTICS_BY[asked["by"]]
    return {name: seen[name] for name in ("period", "counted", "online", "totals", "change", part)}


TOOLS: list[dict[str, Any]] = [
    {
        "name": "analytics",
        "description": "Requests, visitors and page views of all apps in production, by project. With an app's "
                       "name: that app's visits, top pages and where its visitors came from. With by: how much came "
                       "from each page, source, country, device or robot, or which addresses failed, with the "
                       "totals and their change in percent against the time before.",
        "inputSchema": schema({
            "project": {"type": "string", "description": "App name. Leave out for all apps"},
            "period": {"type": "string", "enum": ["24h", "7d", "30d", "90d", "12m"], "description": "7d when left out"},
            "by": {"type": "string", "enum": list(ANALYTICS_BY), "description": "One part of the numbers"},
        }),
        "write": False,
        "handler": lambda c, a: _by(c, a) if a.get("by") else (
            c.app_analytics(a["project"], period=a.get("period") or "7d") if a.get("project")
            else c.analytics(period=a.get("period") or "7d")
        ),
    },
    {
        "name": "analytics_at_cloudflare",
        "description": "What Cloudflare counted for an app's own domains: requests, how many it answered "
                       "by itself, visitors a day and threats.",
        "inputSchema": schema({
            "project": {"type": "string", "description": "App name"},
            "period": {"type": "string", "enum": ["24h", "7d", "30d", "90d"], "description": "7d when left out"},
        }, ["project"]),
        "write": False,
        "handler": lambda c, a: c.app_at_cloudflare(a["project"], period=a.get("period") or "7d"),
    },
    {
        "name": "llm_models",
        "description": "The AI models that are on, with what a million tokens cost in dollars.",
        "inputSchema": schema({}),
        "write": False,
        "handler": lambda c, a: [m for m in c.llm_models()["models"] if m["on"]],
    },
    {
        "name": "usage",
        "description": "What the plan allows, and how much of it is given to apps. For real use, see measured_usage.",
        "inputSchema": schema(),
        "write": False,
        "handler": lambda c, a: c.usage(),
    },
    {
        "name": "measured_usage",
        "description": "What the apps and databases really used, by project: memory and disk in bytes, processor in "
                       "thousandths of one, traffic in bytes, AI in millionths of a dollar. null is unknown, not 0.",
        "inputSchema": schema({
            "period": {"type": "string", "enum": ["24h", "7d", "30d"], "description": "7d when left out"},
        }),
        "write": False,
        "handler": lambda c, a: c.measured_usage(period=a.get("period") or "7d"),
    },
    {
        "name": "explain_error",
        "description": "Diagnose a captured runtime error (from the Errors tab) and get suggested "
                       "fixes (heuristic analysis, AI-enriched when configured). Needs the engine "
                       "app name and the GlitchTip issue id.",
        "inputSchema": schema(
            {
                "project": {"type": "string", "description": "Engine app (compose project) name"},
                "issue_id": {"type": "string", "description": "GlitchTip issue id"},
            },
            ["project", "issue_id"],
        ),
        "write": False,
        "handler": lambda c, a: c.explain_error(a["project"], a["issue_id"]),
    },
    {
        "name": "list_uptime_monitors",
        "description": "List the tenant's HTTP uptime monitors with their latest status "
                       "(up/down/unknown), latency, and last-checked time. Creating/deleting "
                       "monitors and on-demand checks are human-only.",
        "inputSchema": schema(),
        "write": False,
        "handler": lambda c, a: c.list_monitors(),
    },
    {
        "name": "list_notification_channels",
        "description": "List the tenant's outbound webhook notification channels (name, host, "
                       "subscribed events, last delivery status — no secrets). Creating/deleting "
                       "and test-sends are human-only.",
        "inputSchema": schema(),
        "write": False,
        "handler": lambda c, a: _without_addresses(c.list_notifications()),
    },
]
