from app.plugins import Contributes, DeclaredPlugin, Item, PluginMeta

plugin = DeclaredPlugin(
    PluginMeta(
        "analytics", "Analytics", "Visitors and top pages for each project",
        contributes=Contributes(
            project_tabs=(Item("analytics.analytics", "Analytics", 40),),
            overview_cards=(Item("analytics.visitors", "Visitors", 10),),
        ),
    )
)
