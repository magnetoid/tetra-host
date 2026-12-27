from app.modules.account.plugin import AccountPlugin
from app.modules.admin.plugin import AdminPlugin
from app.modules.analytics.plugin import plugin as analytics
from app.modules.apps.plugin import plugin as templates
from app.modules.auth.plugin import AuthPlugin
from app.modules.backups.plugin import BackupsPlugin
from app.modules.billing.plugin import plugin as usage
from app.modules.console.plugin import ConsolePlugin
from app.modules.core.plugin import CorePlugin
from app.modules.dashboard.plugin import DashboardPlugin
from app.modules.databases.plugin import DatabasesPlugin
from app.modules.deploys.plugin import DeploysPlugin
from app.modules.domains.plugin import DomainsPlugin
from app.modules.errors.plugin import plugin as errors
from app.modules.importers.plugin import ImportersPlugin
from app.modules.jobs.plugin import plugin as cron
from app.modules.mail.plugin import MailPlugin
from app.modules.mcp.plugin import McpPlugin
from app.modules.oidc.plugin import OIDCPlugin
from app.modules.panel_mail.plugin import PanelMailPlugin
from app.modules.platform_accounts.plugin import PlatformAccountsPlugin
from app.modules.public.plugin import PublicPlugin
from app.modules.reseller.plugins import addons, ai, storage
from app.modules.security.plugin import plugin as security
from app.modules.uptime.plugin import plugin as uptime
from app.modules.workspaces.plugin import WorkspacesPlugin
from app.plugins import registry


def load_plugins() -> None:
    """Load every plugin. The order is the order of the old menu and of plugin lists."""
    registry.clear()
    registry.add(CorePlugin())
    registry.add(PublicPlugin())
    registry.add(AuthPlugin())
    registry.add(DashboardPlugin())
    registry.add(MailPlugin())
    registry.add(OIDCPlugin())
    registry.add(DomainsPlugin())
    registry.add(AccountPlugin())
    registry.add(AdminPlugin())
    registry.add(WorkspacesPlugin())
    registry.add(DeploysPlugin())
    registry.add(ConsolePlugin())
    registry.add(PlatformAccountsPlugin())
    registry.add(PanelMailPlugin())
    registry.add(DatabasesPlugin())
    registry.add(BackupsPlugin())
    for plugin in (analytics, uptime, errors, cron, templates, usage, storage, security, ai, addons):
        registry.add(plugin)
    registry.add(ImportersPlugin())
    registry.add(McpPlugin())
