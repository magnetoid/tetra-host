from fastapi import FastAPI

from app.modules.analytics.api import router
from app.plugins import Contributes, Item, PluginMeta


class AnalyticsPlugin:
    # The /api/v1/apps/{project}/analytics endpoint of the classic console stays in api/routes.py;
    # what the new console reads is in api.py.
    meta = PluginMeta(
        "analytics", "Analytics", "Visitors and top pages for each project",
        contributes=Contributes(
            project_tabs=(Item("analytics.analytics", "Analytics", 40),),
            overview_cards=(Item("analytics.visitors", "Visitors", 10),),
        ),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)


plugin = AnalyticsPlugin()
