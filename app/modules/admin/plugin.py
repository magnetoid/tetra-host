from app.modules.admin.api import router as api_router
from app.modules.admin.routes import router
from app.modules.infra.api import router as infra_router
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "admin", "Admin", "Platform administration",
        audience="platform_admin", core=True, nav_label="Admin", nav_href="/admin",
    ),
    api_router,
    infra_router,
    router,
)
