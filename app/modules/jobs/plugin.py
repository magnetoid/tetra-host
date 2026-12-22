from fastapi import FastAPI

from app.modules.jobs.api import router
from app.plugins import Contributes, Item, PluginMeta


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
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)


plugin = CronPlugin()
