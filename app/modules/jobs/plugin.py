from app.plugins import Contributes, DeclaredPlugin, Item, PluginMeta

plugin = DeclaredPlugin(
    PluginMeta(
        "cron", "Cron jobs", "Runs tasks on a schedule",
        pauses="Scheduled jobs stop running until you switch it on again.",
        contributes=Contributes(project_settings=(Item("cron.cron-jobs", "Cron jobs", 70),)),
    )
)
