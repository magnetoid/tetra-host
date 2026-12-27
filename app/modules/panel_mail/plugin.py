from fastapi import FastAPI

from app.modules.panel_mail.routes import router
from app.plugins import Contributes, Item, PluginMeta


class PanelMailPlugin:
    meta = PluginMeta(
        "panel-mail",
        "Email",
        "The panel's own email: links for a new password, invitations and notices",
        core=True,
        contributes=Contributes(admin_sections=(Item("panel-mail.email", "Email", 58),)),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
