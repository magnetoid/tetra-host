from app.models.team import TEAM_MANAGERS
from app.modules.ai.api import router as models_router
from app.modules.ai.gateway_api import router as gateway_router
from app.modules.reseller.addons_api import router as addons_router
from app.modules.reseller.ai_api import router as ai_router
from app.modules.reseller.ai_project_api import router as ai_project_router
from app.modules.reseller.storage_api import router as storage_router
from app.modules.reseller.storage_project_api import router as storage_project_router
from app.plugins import Contributes, Item, Plugin, PluginMeta, Setting

MANAGERS = tuple(sorted(TEAM_MANAGERS))

storage = Plugin(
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
    storage_project_router,
)

ai = Plugin(
    PluginMeta(
        "ai", "AI models", "Model access and spending limits for your apps",
        pauses="Keys stop getting answers. Older keys that OpenRouter made keep working and costing money.",
        contributes=Contributes(
            menu=(Item("ai.llm-models", "LLM models", 17),),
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
    ai_project_router,
    models_router,
    gateway_router,
)

addons = Plugin(
    PluginMeta(
        "addons", "Add-ons", "Cloudflare plans and other paid extras",
        contributes=Contributes(team_settings=(Item("addons.add-ons", "Add-ons", 40),)),
    ),
    addons_router,
)
