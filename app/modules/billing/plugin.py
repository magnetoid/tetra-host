from app.plugins import Contributes, DeclaredPlugin, Item, PluginMeta

# Plans, credits and what a team uses. Limits stay enforced when it is off.
plugin = DeclaredPlugin(
    PluginMeta(
        "usage", "Usage and billing", "Plans, limits and what you use",
        contributes=Contributes(
            menu=(Item("usage.usage", "Usage", 40),),
            admin_sections=(
                Item("usage.plans", "Plans", 40),
                Item("usage.ai-credits", "AI credits", 50),
            ),
        ),
    )
)
