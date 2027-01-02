"""Connects the panel with GitHub: a team picks a repository, and every push is deployed (ADR 0037)."""

from app.modules.github.api import router
from app.modules.github.links import GitHubHost
from app.plugins import Contributes, Item, Plugin, PluginMeta
from app.services.code_hosts import add_host

# It is asked also while the plugin is off, and then says why an app can't be built.
add_host(GitHubHost())

plugin = Plugin(
    PluginMeta(
        "github", "GitHub", "Connect GitHub with one click, pick a repository, and every push is deployed",
        pauses="Apps go on running, but pushes aren't deployed. The connection is kept.",
        contributes=Contributes(
            git_sources=(Item("github.repositories", "From GitHub", 10),),
            git_settings=(Item("github.app", "GitHub", 10),),
            team_settings=(Item("github.github", "GitHub", 45),),
            admin_sections=(Item("github.github", "GitHub", 59),),
        ),
    ),
    router,
)
