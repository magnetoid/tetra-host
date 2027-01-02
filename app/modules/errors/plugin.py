from app.modules.errors.api import apps_router, router
from app.plugins import Contributes, Item, Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "errors", "Errors", "Collects crashes from your apps",
        contributes=Contributes(app_cards=(Item("errors.errors", "Errors", 30, for_limited="look"),)),
    ),
    router,
    apps_router,
)
