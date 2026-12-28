"""What platform admins see of every account. Its section is declared in ``modules/core``. A
person's own settings are ``modules/account``."""

from app.modules.platform_accounts.api import router
from app.modules.platform_accounts.tenants_api import router as tenants_router
from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta("platform-accounts", "Accounts", "Every account on the platform", core=True),
    router,
    tenants_router,
)
