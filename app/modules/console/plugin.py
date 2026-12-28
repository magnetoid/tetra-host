"""What ``apps/console`` reads about projects. Its screens are declared in ``modules/core``."""

from app.modules.console.api import router
from app.modules.console.imports_api import router as imports_router
from app.modules.console.team_api import router as team_router
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta("console", "Console", "Projects as the console shows them", core=True),
    router,
    team_router,
    imports_router,
)
