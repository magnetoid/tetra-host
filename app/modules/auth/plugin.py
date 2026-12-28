from app.modules.auth.api import router as api_router
from app.modules.auth.routes import router
from app.modules.sso.api import router as sso_router
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "auth", "Auth", "Login and sessions",
        core=True, nav_label="Login", nav_href="/auth/login",
    ),
    api_router,
    sso_router,
    router,
)
