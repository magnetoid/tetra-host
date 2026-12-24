from fastapi import APIRouter, FastAPI

from app.models.team import TEAM_MANAGERS
from app.modules.reseller.ai_api import router as ai_router
from app.modules.reseller.storage_api import router as storage_router
from app.plugins import Contributes, DeclaredPlugin, Item, PluginMeta, Setting

MANAGERS = tuple(sorted(TEAM_MANAGERS))


class Mounted:
    """A plugin whose team endpoints live in ``app/api/routes.py`` and whose project endpoints,
    for the new console, in a router of its own."""

    def __init__(self, meta: PluginMeta, router: APIRouter) -> None:
        self.meta = meta
        self.router = router

    def register(self, app: FastAPI) -> None:
        app.include_router(self.router)


storage = Mounted(
    PluginMeta(
        "storage", "File storage", "Space for uploads and large files",
        contributes=Contributes(
            overview_services=(Item("storage.storage", "File storage", 30),),
            project_tabs=(Item("storage.storage", "Storage", 58),),
            # The team's buckets of no project, made before projects had them.
            team_settings=(Item("storage.storage", "File storage", 60),),
            new_items=(Item("storage.storage", "File storage", 60, "Space for uploads and media", roles=MANAGERS),),
        ),
    ),
    storage_router,
)

ai = Mounted(
    PluginMeta(
        "ai", "AI models", "Model access and spending limits for your apps",
        pauses="Existing keys keep working and costing money.",
        contributes=Contributes(
            project_settings=(Item("ai.ai-access", "AI access", 80),),
            # The team's keys of no project, made before projects had them.
            team_settings=(Item("ai.ai-access", "AI access", 65),),
            new_items=(
                Item("ai.ai-access", "AI model access", 70, "Create a key with a spending limit", roles=MANAGERS),
            ),
        ),
        settings=(
            Setting(
                "most", "Largest monthly limit of a key, in dollars", "0", kind="number", most=100_000,
                help="For new keys and changed limits. 0 means any limit.",
            ),
        ),
    ),
    ai_router,
)

addons = DeclaredPlugin(
    PluginMeta(
        "addons", "Add-ons", "Cloudflare plans and other paid extras",
        contributes=Contributes(team_settings=(Item("addons.add-ons", "Add-ons", 40),)),
    )
)
