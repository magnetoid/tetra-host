from fastapi import FastAPI

from app.models.team import TEAM_MANAGERS
from app.modules.mail.api import router as api_router
from app.modules.mail.backups_api import router as backups_router
from app.modules.mail.project_api import router as project_router
from app.modules.mail.routes import router
from app.plugins import Contributes, Item, PluginMeta


class MailPlugin:
    meta = PluginMeta(
        "mail", "Mail", "Mailboxes and forwarding on your domains",
        core=True,
        contributes=Contributes(
            project_tabs=(Item("mail.mail", "Mail", 57),),
            overview_services=(Item("mail.mail", "Mail", 10),),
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
        app.include_router(backups_router)
        app.include_router(project_router)
        app.include_router(router)
