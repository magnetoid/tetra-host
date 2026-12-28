"""No nav entry — OIDC is a machine + redirect surface (Mailcow ⇄ Tetra), not a page. Endpoints stay
dormant until `oidc_configured`."""

from app.modules.oidc.routes import router
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta("oidc", "OIDC", "OIDC Identity Provider for webmail SSO", core=True),
    router,
)
