from fastapi import FastAPI

from app.modules.errors.api import router
from app.plugins import Contributes, Item, PluginMeta


class ErrorsPlugin:
    # /api/v1/apps/{project}/errors, for `tetra` and AI apps, is in api/routes.py; what the console
    # reads is in api.py.
    meta = PluginMeta(
        "errors", "Errors", "Collects crashes from your apps",
        contributes=Contributes(app_cards=(Item("errors.errors", "Errors", 30),)),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)


plugin = ErrorsPlugin()
