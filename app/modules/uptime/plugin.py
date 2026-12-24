from fastapi import FastAPI

from app.modules.uptime.api import router
from app.plugins import Choice, Contributes, Item, PluginMeta, Setting


class UptimePlugin:
    # The checks themselves are in app/services/uptime.py, the classic console's endpoints
    # (/api/v1/account/monitors) in api/routes.py, and what the new console reads in api.py.
    meta = PluginMeta(
        "uptime", "Uptime", "Checks your sites and alerts you when one is down",
        pauses="Checks and alerts stop until you switch it on again.",
        contributes=Contributes(
            overview_cards=(Item("uptime.uptime", "Uptime", 20),),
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
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)


plugin = UptimePlugin()
