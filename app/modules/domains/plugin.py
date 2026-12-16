from fastapi import Depends, FastAPI

from app.modules.dns.routes import router as dns_router
from app.modules.domains.api import router as api_router
from app.plugins import Contributes, Item, PluginMeta
from app.routes.deps import require_plugin_page


class DomainsPlugin:
    # Custom domains and DNS are one plugin to people. Most JSON endpoints live on the
    # central /api/v1 contract, those for the console in api.py. The old server-rendered /dns pages are registered here.
    meta = PluginMeta(
        "domains", "Domains", "Custom domains, DNS records and certificates",
        contributes=Contributes(
            menu=(Item("domains.domains", "Domains", 20),),
            project_tabs=(Item("domains.domains", "Domains", 50),),
            new_items=(Item("domains.domain", "Domain", 20, "Connect a domain you own"),),
        ),
        nav_label="DNS", nav_href="/dns",
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(api_router)
        app.include_router(dns_router, dependencies=[Depends(require_plugin_page("domains"))])
