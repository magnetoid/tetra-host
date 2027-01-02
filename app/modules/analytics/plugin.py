"""What reads the router's log is in counting.py."""

from app.modules.analytics.api import apps_router, router
from app.plugins import Choice, Contributes, Item, Plugin, PluginMeta, Setting

plugin = Plugin(
    PluginMeta(
        "analytics", "Analytics", "Requests, visitors and top pages, counted from the server's log",
        contributes=Contributes(
            menu=(Item("analytics.analytics", "Analytics", 25),),
            project_tabs=(Item("analytics.analytics", "Analytics", 40, for_limited="look"),),
            overview_cards=(Item("analytics.visitors", "Visitors", 10, for_limited="look"),),
            project_numbers=(Item("analytics.visitors", "Visitors", 10),),
        ),
        settings=(
            Setting(
                "keep_days", "Keep numbers for", "365",
                help="Older ones are deleted every night. Single visits go after 90 days at the latest.",
                choices=(
                    Choice("30", "30 days"), Choice("60", "60 days"), Choice("90", "90 days"), Choice("365", "A year"),
                ),
            ),
            Setting(
                "own_addresses", "Don't count visits from", "", kind="addresses",
                help="IP addresses of your office or home, separated by commas. Their requests still count, "
                "but not as page views or visitors.",
            ),
        ),
    ),
    router,
    apps_router,
)
