"""The checks themselves are in app/services/uptime.py."""

from app.modules.uptime.api import router
from app.modules.uptime.project_api import router as project_router
from app.plugins import Choice, Contributes, Item, Plugin, PluginMeta, Setting

plugin = Plugin(
    PluginMeta(
        "uptime", "Uptime", "Checks your sites and alerts you when one is down",
        pauses="Checks and alerts stop until you switch it on again.",
        contributes=Contributes(
            overview_cards=(Item("uptime.uptime", "Uptime", 20, for_limited="look"),),
            project_settings=(Item("uptime.alerts", "Uptime", 60),),
            # The team's checks of no project, made before projects had them.
            team_settings=(Item("uptime.uptime", "Uptime", 50),),
        ),
        settings=(
            Setting(
                "failures", "Call a site down after", "1",
                help="Sites are checked once a minute. A higher number leaves out short hiccups, and alerts come later.",
                choices=(
                    Choice("1", "1 failed check"), Choice("2", "2 failed checks in a row"),
                    Choice("3", "3 failed checks in a row"), Choice("5", "5 failed checks in a row"),
                ),
            ),
        ),
    ),
    router,
    project_router,
)
