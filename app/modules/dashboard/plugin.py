from fastapi import FastAPI

from app.modules.dashboard.routes import router
from app.plugins import PluginMeta


class DashboardPlugin:
    meta = PluginMeta(
        "dashboard", "Dashboard", "Overview and stats",
        core=True, nav_label="Dashboard", nav_href="/dashboard",
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
