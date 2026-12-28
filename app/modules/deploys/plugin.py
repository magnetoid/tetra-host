from app.modules.deploys.api import router
from app.modules.deploys.hooks_api import router as hooks
from app.modules.deploys.repositories_api import router as repositories
from app.modules.deploys.volumes_api import router as volumes
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta("deploys", "Deployments", "Builds apps from Git and puts them live", core=True),
    router,
    hooks,
    repositories,
    volumes,
)
