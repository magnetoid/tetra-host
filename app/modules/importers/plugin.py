"""Used from the command line (`tetra import ...`); the console has no page for it yet."""

from app.modules.importers.api import router
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "importers",
        "Importers",
        "Move existing Coolify apps onto the Tetra Engine",
        audience="platform_admin",
    ),
    router,
)
