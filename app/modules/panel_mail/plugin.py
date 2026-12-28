from app.modules.panel_mail.api import router
from app.plugins import Contributes, Item, Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "panel-mail",
        "Email",
        "The panel's own email: links for a new password, invitations and notices",
        core=True,
        contributes=Contributes(admin_sections=(Item("panel-mail.email", "Email", 58),)),
    ),
    router,
)
