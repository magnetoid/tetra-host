from fastapi import FastAPI

from app.modules.databases.routes import router
from app.plugins import Contributes, Item, PluginMeta


class DatabasesPlugin:
    # API-only: the console (apps/web) renders databases; no Jinja nav entry.
    meta = PluginMeta(
        "databases",
        "Databases",
        "Postgres, MySQL, MariaDB and Redis with backups",
        contributes=Contributes(
            project_settings=(Item("databases.backups", "Backups", 50),),
            new_items=(
                Item("databases.database", "Database", 40, "Postgres, MySQL, MariaDB or Redis"),
            ),
        ),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
