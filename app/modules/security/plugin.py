from fastapi import FastAPI

from app.modules.security.api import router
from app.plugins import Contributes, Item, PluginMeta


class SecurityPlugin:
    meta = PluginMeta(
        "security", "Security", "What to put right in a project so that nobody gets in who shouldn't",
        contributes=Contributes(project_tabs=(Item("security.security", "Security", 59),)),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)


plugin = SecurityPlugin()
