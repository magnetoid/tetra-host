from fastapi import Depends, FastAPI

from app.models.team import TEAM_MANAGERS
from app.modules.mail.api import router as api_router
from app.modules.mail.routes import router
from app.plugins import Contributes, Item, PluginMeta
from app.routes.deps import require_plugin_page


class MailPlugin:
    meta = PluginMeta(
        "mail", "Mail", "Mailboxes and forwarding on your domains",
        requires=("domains",),
        contributes=Contributes(
            domain_tabs=(Item("mail.mail", "Mail", 30),),
            new_items=(
                Item(
                    "mail.mailbox", "Mailbox", 30, "Create an address on your domain",
                    roles=tuple(sorted(TEAM_MANAGERS)),
                ),
            ),
        ),
        nav_label="Mail", nav_href="/mail",
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(api_router)
        app.include_router(router, dependencies=[Depends(require_plugin_page("mail"))])
