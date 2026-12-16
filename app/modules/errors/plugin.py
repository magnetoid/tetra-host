from app.plugins import Contributes, DeclaredPlugin, Item, PluginMeta

plugin = DeclaredPlugin(
    PluginMeta(
        "errors", "Errors", "Collects crashes from your apps",
        contributes=Contributes(overview_cards=(Item("errors.errors", "Errors", 30),)),
    )
)
