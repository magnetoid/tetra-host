from fastapi import FastAPI

from app.modules.errors.api import router
from app.plugins import Contributes, Item, PluginMeta


class ErrorsPlugin:
    # The classic console's /api/v1/apps/{project}/errors endpoints stay in api/routes.py; what
    # the new console reads is in api.py.
    meta = PluginMeta(
        "errors", "Errors", "Collects crashes from your apps",
        contributes=Contributes(overview_cards=(Item("errors.errors", "Errors", 30),)),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)


plugin = ErrorsPlugin()
