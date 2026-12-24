from fastapi import FastAPI

from app.modules.analytics.api import apps_router, router
from app.plugins import Contributes, Item, PluginMeta


class AnalyticsPlugin:
    # /api/v1/apps/{project}/analytics, for the classic console and `tetra`, is in api/routes.py;
    # what the new console reads is in api.py, and what reads the router's log is in counting.py.
    meta = PluginMeta(
        "analytics", "Analytics", "Requests, visitors and top pages, counted from the server's log",
        contributes=Contributes(
            menu=(Item("analytics.analytics", "Analytics", 25),),
            project_tabs=(Item("analytics.analytics", "Analytics", 40),),
            overview_cards=(Item("analytics.visitors", "Visitors", 10),),
        ),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
        app.include_router(apps_router)


plugin = AnalyticsPlugin()
