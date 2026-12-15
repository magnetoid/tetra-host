from app.plugins import Contributes, DeclaredPlugin, Item, PluginMeta

storage = DeclaredPlugin(
    PluginMeta(
        "storage", "File storage", "Space for uploads and large files",
        contributes=Contributes(
            overview_cards=(Item("storage.storage", "File storage", 40),),
            new_items=(Item("storage.storage", "File storage", 60, "Space for uploads and media"),),
        ),
    )
)

ai = DeclaredPlugin(
    PluginMeta(
        "ai", "AI models", "Model access and spending limits for your apps",
        pauses="Existing keys keep working and costing money.",
        contributes=Contributes(
            project_settings=(Item("ai.ai-access", "AI access", 80),),
            new_items=(
                Item("ai.ai-access", "AI model access", 70, "Create a key with a spending limit"),
            ),
        ),
    )
)

addons = DeclaredPlugin(
    PluginMeta(
        "addons", "Add-ons", "Cloudflare plans and other paid extras",
        contributes=Contributes(team_settings=(Item("addons.add-ons", "Add-ons", 40),)),
    )
)
