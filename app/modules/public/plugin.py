from fastapi import FastAPI

from app.modules.public.routes import router
from app.plugins import PluginMeta


class PublicPlugin:
    meta = PluginMeta("public", "Public", "Landing pages", core=True, nav_label="Home", nav_href="/")

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
