"""The scheduler is in app/modules/jobs/service.py."""

from app.modules.jobs.api import router
from app.modules.jobs.project_api import router as project_router
from app.plugins import Choice, Contributes, Item, Plugin, PluginMeta, Setting

plugin = Plugin(
    PluginMeta(
        "cron", "Cron jobs", "Runs tasks on a schedule",
        pauses="Scheduled jobs stop running until you switch it on again.",
        contributes=Contributes(
            project_settings=(Item("cron.cron-jobs", "Cron jobs", 70),),
            # The team's jobs of no project, made before projects had them.
            team_settings=(Item("cron.cron-jobs", "Cron jobs", 55),),
        ),
        settings=(
            Setting(
                "patience", "Wait for an answer", "30",
                help="A job that hasn't answered by then counts as failed.",
                choices=(Choice("10", "10 seconds"), Choice("30", "30 seconds"), Choice("60", "60 seconds")),
            ),
        ),
    ),
    router,
    project_router,
)
