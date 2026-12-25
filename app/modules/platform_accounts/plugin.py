from fastapi import FastAPI

from app.modules.platform_accounts.routes import router
from app.plugins import PluginMeta


class PlatformAccountsPlugin:
    """What platform admins see of every account. Its section is declared in ``modules/core``.
    A person's own settings are ``modules/account``."""

    meta = PluginMeta("platform-accounts", "Accounts", "Every account on the platform", core=True)

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
