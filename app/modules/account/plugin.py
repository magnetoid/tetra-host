"""Empty nav_href: the account page is reached from the header dropdown, not the sidebar nav."""

from app.modules.account.api import router as api_router
from app.modules.account.routes import router
from app.modules.team.api import router as team_router
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta("account", "Account", "Your profile and settings", core=True),
    api_router,
    team_router,
    router,
)
