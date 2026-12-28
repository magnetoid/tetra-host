from app.modules.dashboard.api import router as api_router
from app.modules.dashboard.routes import router
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "dashboard", "Dashboard", "Overview and stats",
        core=True, nav_label="Dashboard", nav_href="/dashboard",
    ),
    api_router,
    router,
)
