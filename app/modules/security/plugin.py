from app.modules.security.api import router
from app.plugins import Contributes, Item, Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "security", "Security", "What to put right in a project so that nobody gets in who shouldn't",
        contributes=Contributes(
            menu=(Item("security.security", "Security", 27),),
            project_tabs=(Item("security.security", "Security", 59),),
        ),
    ),
    router,
)
