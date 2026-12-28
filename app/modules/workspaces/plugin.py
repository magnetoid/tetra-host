"""API-only: the console renders the hierarchy; no Jinja nav entry."""

from app.modules.workspaces.api import router
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "workspaces",
        "Workspaces",
        "Team → project → environment → app hierarchy",
        core=True,
    ),
    router,
)
