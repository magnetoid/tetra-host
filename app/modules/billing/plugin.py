from fastapi import FastAPI

from app.modules.billing.api import router
from app.plugins import Contributes, Item, PluginMeta


class UsagePlugin:
    """Plans, credits and what a team uses. Limits stay enforced when it is off, and nothing is
    measured for a team without it. Plans and credits are in api/routes.py."""

    meta = PluginMeta(
        "usage", "Usage and billing", "Plans, limits and what you use",
        contributes=Contributes(
            menu=(Item("usage.usage", "Usage", 40),),
            admin_sections=(
                Item("usage.plans", "Plans", 40),
                Item("usage.ai-credits", "AI credits", 50),
            ),
        ),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)


plugin = UsagePlugin()
