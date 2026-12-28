from fastapi import FastAPI

from app.modules.backups.api import admin_router, router
from app.modules.backups.runner import forget_stack
from app.plugins import Contributes, Item, PluginMeta
from app.services.removals import when_data_goes


class BackupsPlugin:
    meta = PluginMeta(
        "backups",
        "Backups",
        "Every night a copy of each app's files and databases, on this server and off it",
        contributes=Contributes(
            project_settings=(Item("backups.backups", "Backups", 50),),
            app_settings=(Item("backups.backups", "Backups", 50),),
            admin_sections=(Item("backups.backups", "Backups", 55),),
        ),
        pauses="No app is backed up while this is off. Backups that exist are kept until their date.",
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
        app.include_router(admin_router)
        when_data_goes(forget_stack)


plugin = BackupsPlugin()
