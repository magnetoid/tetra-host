from fastapi import FastAPI

from app.modules.analytics.api import apps_router, router
from app.plugins import Choice, Contributes, Item, PluginMeta, Setting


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
        settings=(
            Setting(
                "keep_days", "Keep numbers for", "90", help="Older ones are deleted every night.",
                choices=(Choice("30", "30 days"), Choice("60", "60 days"), Choice("90", "90 days")),
            ),
            Setting(
                "own_addresses", "Don't count visits from", "", kind="addresses",
                help="IP addresses of your office or home, separated by commas. Their requests still count, "
                "but not as page views or visitors.",
            ),
        ),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
        app.include_router(apps_router)


plugin = AnalyticsPlugin()
