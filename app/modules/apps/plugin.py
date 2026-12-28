from app.modules.apps.api import router
from app.plugins import Contributes, Item, Plugin, PluginMeta

# Installing from the catalogue. Running apps are the core's, however they were added.
plugin = Plugin(
    PluginMeta(
        "templates", "Templates", "Ready-made apps such as WordPress and Ghost",
        contributes=Contributes(
            new_items=(
                Item(
                    "templates.template", "App from a template", 50, "WordPress, Ghost and others",
                    in_project="App from a template",
                ),
            ),
        ),
    ),
    router,
)
