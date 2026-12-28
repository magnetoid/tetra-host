from app.modules.public.routes import router
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta("public", "Public", "Landing pages", core=True, nav_label="Home", nav_href="/"),
    router,
)
