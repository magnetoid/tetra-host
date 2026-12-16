from app.plugins import Contributes, DeclaredPlugin, Item, PluginMeta

# The checks themselves are in app/services/uptime.py.
plugin = DeclaredPlugin(
    PluginMeta(
        "uptime", "Uptime", "Checks your sites and alerts you when one is down",
        pauses="Checks and alerts stop until you switch it on again.",
        contributes=Contributes(
            overview_cards=(Item("uptime.uptime", "Uptime", 20),),
            project_settings=(Item("uptime.alerts", "Alerts", 60),),
        ),
    )
)
