from fastapi import FastAPI

from app.models.team import TEAM_MANAGERS
from app.modules.dns.project_api import router as project_dns_router
from app.modules.dns.routes import router as dns_router
from app.modules.domains.api import router as api_router
from app.plugins import Contributes, Item, PluginMeta


class DomainsPlugin:
    # Custom domains and DNS are one part of the core. Most JSON endpoints live on the central
    # /api/v1 contract, those for the console in api.py. The old server-rendered /dns pages are
    # registered here.
    meta = PluginMeta(
        "domains", "Domains", "Custom domains, DNS records and certificates",
        # A panel without DNS can't open an app, so it is part of the system.
        core=True,
        contributes=Contributes(
            menu=(Item("domains.domains", "Domains", 20),),
            project_tabs=(Item("domains.domains", "Domains", 50), Item("domains.dns", "DNS", 53)),
            app_tabs=(Item("domains.domains", "Domains", 40),),
            overview_services=(Item("domains.dns", "DNS", 20),),
            domain_tabs=(Item("domains.dns", "DNS", 10), Item("domains.web", "Web", 20)),
            new_items=(
                Item(
                    "domains.domain", "Domain", 20, "Connect a domain you own",
                    roles=tuple(sorted(TEAM_MANAGERS)),
                ),
            ),
        ),
        nav_label="DNS", nav_href="/dns",
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(api_router)
        app.include_router(project_dns_router)
        app.include_router(dns_router)
