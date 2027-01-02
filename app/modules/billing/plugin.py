"""Plans, credits and what a team uses. Limits stay enforced when it is off, and nothing is measured
for a team without it. Which plans there are is in ``modules/plans``."""

from app.modules.billing.api import router
from app.modules.plans.api import router as plans_router
from app.plugins import Contributes, Item, Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "usage", "Usage and billing", "Plans, limits and what you use",
        contributes=Contributes(
            menu=(Item("usage.usage", "Usage", 40),),
            use_cards=(Item("usage.usage", "What it uses", 10, for_limited="look"),),
            project_numbers=(Item("usage.memory", "Memory", 20),),
            admin_sections=(
                Item("usage.plans", "Plans", 40),
                Item("usage.ai-credits", "AI credits", 50),
            ),
        ),
    ),
    router,
    plans_router,
)
