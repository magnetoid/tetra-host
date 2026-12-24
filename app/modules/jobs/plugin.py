from fastapi import FastAPI

from app.modules.jobs.api import router
from app.plugins import Choice, Contributes, Item, PluginMeta, Setting


class CronPlugin:
    # The scheduler is in app/modules/jobs/service.py, the classic console's endpoints in
    # api/routes.py, and what the new console reads in api.py.
    meta = PluginMeta(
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
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)


plugin = CronPlugin()
