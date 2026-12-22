from fastapi import FastAPI

from app.modules.uptime.api import router
from app.plugins import Contributes, Item, PluginMeta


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
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)


plugin = UptimePlugin()
