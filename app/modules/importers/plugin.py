from fastapi import Depends, FastAPI

from app.api.deps import require_plugin
from app.modules.importers.routes import router
from app.plugins import PluginMeta


class ImportersPlugin:
    # API-only for now (CLI: `tetra import ...`); no panel nav entry.
    meta = PluginMeta(
        "importers",
        "Importers",
        "Move existing Coolify apps onto the Tetra Engine",
        audience="platform_admin",
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(
            router, dependencies=[Depends(require_plugin("importers", level="platform"))]
        )
