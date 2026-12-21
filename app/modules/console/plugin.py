from fastapi import FastAPI

from app.modules.console.routes import router
from app.modules.console.team_routes import router as team_router
from app.plugins import PluginMeta


class ConsolePlugin:
    """What ``apps/console`` reads about projects. Its screens are declared in ``modules/core``."""

    meta = PluginMeta("console", "Console", "Projects as the console shows them", core=True)

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
        app.include_router(team_router)
