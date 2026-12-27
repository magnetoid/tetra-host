from fastapi import FastAPI

from app.modules.deploys.repositories import router as repositories
from app.modules.deploys.routes import router
from app.modules.deploys.volume_routes import router as volumes
from app.plugins import PluginMeta


class DeploysPlugin:
    """Part of the core. Its older routes are still in ``app/api/routes.py``."""

    meta = PluginMeta("deploys", "Deployments", "Builds apps from Git and puts them live", core=True)

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
        app.include_router(repositories)
        app.include_router(volumes)
