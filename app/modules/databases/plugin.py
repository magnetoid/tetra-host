from fastapi import Depends, FastAPI

from app.api.deps import require_plugin
from app.modules.databases.routes import router
from app.plugins import Contributes, Item, PluginMeta, Setting


class DatabasesPlugin:
    # API-only: the console (apps/web) renders databases; no Jinja nav entry.
    meta = PluginMeta(
        "databases",
        "Databases",
        "Postgres, MySQL, MariaDB and Redis with backups",
        contributes=Contributes(
            project_settings=(Item("databases.schedule", "Database backups", 51),),
            service_pages=(Item("databases.databases", "Database", 10, kind="database"),),
            new_items=(
                Item("databases.database", "Database", 40, "Postgres, MySQL, MariaDB or Redis", in_project="Database"),
            ),
        ),
        settings=(
            Setting(
                "backup_time", "Back up new databases at", "03:00", kind="time",
                help="Every day, in UTC. Databases you have keep their time, which is in their project's settings.",
            ),
            Setting(
                "backup_keep", "Backups to keep of a new database", "7", kind="number", least=1, most=90,
                help="One is made each day, and the oldest are deleted.",
            ),
        ),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router, dependencies=[Depends(require_plugin("databases"))])
