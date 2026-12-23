from fastapi import FastAPI

from app.modules.analytics import counting
from app.modules.analytics.api import router
from app.plugins import Contributes, Item, PluginMeta


class AnalyticsPlugin:
    # /api/v1/apps/{project}/analytics, for the classic console and `tetra`, is in api/routes.py;
    # what the new console reads is in api.py, and what counts is in counting.py.
    meta = PluginMeta(
        "analytics", "Analytics", "Visitors and top pages, counted by the panel itself",
        contributes=Contributes(
            menu=(Item("analytics.analytics", "Analytics", 25),),
            project_tabs=(Item("analytics.analytics", "Analytics", 40),),
            overview_cards=(Item("analytics.visitors", "Visitors", 10),),
        ),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
        app.include_router(counting.router)
        counting.keep_visitors_out_of_the_log()


plugin = AnalyticsPlugin()
