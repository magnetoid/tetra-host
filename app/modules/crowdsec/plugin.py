"""Attacks on apps, found by CrowdSec. How it runs is in watching.py."""

from app.models.admin import ROLE_OWNER, ROLE_PLATFORM_ADMIN
from app.models.team import ROLE_ADMIN
from app.modules.crowdsec.api import admin_router, router
from app.plugins import Contributes, Item, Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "crowdsec", "Attacks", "Who attacks your apps, found by CrowdSec in the server's log", requires=("security",),
        pauses="Nobody watches for attacks. Those that were found are kept.",
        contributes=Contributes(
            security_tabs=(
                Item("crowdsec.attacks", "Attacks", 20, roles=(ROLE_PLATFORM_ADMIN, ROLE_OWNER, ROLE_ADMIN)),
            ),
            security_cards=(Item("crowdsec.attacks", "Attacks", 10),),
            project_numbers=(Item("crowdsec.attacks", "Attacks", 30),),
            admin_sections=(Item("crowdsec.security", "Security", 56),),
        ),
    ),
    router,
    admin_router,
)
