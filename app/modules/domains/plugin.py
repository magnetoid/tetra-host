"""Custom domains and DNS are one part of the core."""

from app.models.team import TEAM_MANAGERS
from app.modules.dns.accounts_api import router as cloudflare_accounts_router
from app.modules.dns.api import router as dns_router
from app.modules.dns.project_api import router as project_dns_router
from app.modules.dns.routes import router as old_dns_pages
from app.modules.domains.api import router
from app.plugins import Contributes, Item, Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "domains", "Domains", "Custom domains, DNS records and certificates",
        # A panel without DNS can't open an app, so it is part of the system.
        core=True,
        contributes=Contributes(
            menu=(Item("domains.domains", "Domains", 20),),
            project_tabs=(Item("domains.dns", "DNS", 53),),
            app_tabs=(Item("domains.domains", "Domains", 40),),
            overview_services=(Item("domains.dns", "DNS", 20),),
            admin_sections=(Item("domains.cloudflare", "Cloudflare", 59),),
            domain_tabs=(Item("domains.dns", "DNS", 10), Item("domains.web", "Web", 20)),
            new_items=(
                Item(
                    "domains.domain", "Domain", 20, "Connect a domain you own",
                    roles=tuple(sorted(TEAM_MANAGERS)),
                ),
            ),
        ),
        nav_label="DNS", nav_href="/dns",
    ),
    router,
    dns_router,
    project_dns_router,
    cloudflare_accounts_router,
    old_dns_pages,
)
