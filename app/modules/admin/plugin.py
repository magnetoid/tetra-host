from fastapi import FastAPI

from app.modules.admin.routes import router
from app.plugins import PluginMeta


class AdminPlugin:
    meta = PluginMeta(
        "admin", "Admin", "Platform administration",
        audience="platform_admin", core=True, nav_label="Admin", nav_href="/admin",
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
