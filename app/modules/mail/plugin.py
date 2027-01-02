from app.models.team import TEAM_MANAGERS
from app.modules.mail.api import router as api_router
from app.modules.mail.backups_api import router as backups_router
from app.modules.mail.project_api import router as project_router
from app.modules.mail.routes import router
from app.plugins import Contributes, Item, Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "mail", "Mail", "Mailboxes and forwarding on your domains",
        core=True,
        contributes=Contributes(
            project_tabs=(Item("mail.mail", "Mail", 57, for_limited=True),),
            overview_services=(Item("mail.mail", "Mail", 10, for_limited=True),),
            domain_tabs=(Item("mail.mail", "Mail", 30, for_limited=True),),
            new_items=(
                Item(
                    "mail.mailbox", "Mailbox", 30, "Create an address on your domain",
                    roles=tuple(sorted(TEAM_MANAGERS)),
                ),
            ),
        ),
        nav_label="Mail", nav_href="/mail",
    ),
    api_router,
    backups_router,
    project_router,
    router,
)
