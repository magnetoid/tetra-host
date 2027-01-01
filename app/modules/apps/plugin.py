from app.modules.apps.api import router
from app.modules.apps.marketplace_api import router as marketplace_router
from app.modules.apps.popular_api import router as popular_router
from app.plugins import Contributes, Item, Plugin, PluginMeta

# Installing from the catalogue. Running apps are the core's, however they were added.
plugin = Plugin(
    PluginMeta(
        "templates", "Marketplace", "Ready-made apps such as WordPress and Ghost",
        contributes=Contributes(
            menu=(Item("templates.marketplace", "Marketplace", 15),),
            new_items=(
                Item(
                    "templates.template", "App from the marketplace", 50, "WordPress, Ghost and others",
                    in_project="App from the marketplace",
                ),
            ),
        ),
    ),
    router,
    # Before the marketplace's, where a name in this place is an app's.
    popular_router,
    marketplace_router,
)
