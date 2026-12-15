from fastapi import FastAPI

from app.modules.mail.routes import router
from app.plugins import Contributes, Item, PluginMeta


class MailPlugin:
    meta = PluginMeta(
        "mail", "Mail", "Mailboxes and forwarding on your domains",
        requires=("domains",),
        contributes=Contributes(
            new_items=(Item("mail.mailbox", "Mailbox", 30, "Create an address on your domain"),),
        ),
        nav_label="Mail", nav_href="/mail",
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
