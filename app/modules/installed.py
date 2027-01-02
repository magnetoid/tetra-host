"""Every plugin of the panel. A new one is added here."""

from app.modules.account.plugin import plugin as account
from app.modules.admin.plugin import plugin as admin
from app.modules.analytics.plugin import plugin as analytics
from app.modules.apps.plugin import plugin as templates
from app.modules.auth.plugin import plugin as auth
from app.modules.backups.plugin import plugin as backups
from app.modules.billing.plugin import plugin as usage
from app.modules.console.plugin import plugin as console
from app.modules.core.plugin import plugin as core
from app.modules.crowdsec.plugin import plugin as crowdsec
from app.modules.dashboard.plugin import plugin as dashboard
from app.modules.databases.plugin import plugin as databases
from app.modules.deploys.plugin import plugin as deploys
from app.modules.domains.plugin import plugin as domains
from app.modules.errors.plugin import plugin as errors
from app.modules.importers.plugin import plugin as importers
from app.modules.jobs.plugin import plugin as cron
from app.modules.mail.plugin import plugin as mail
from app.modules.mcp.plugin import plugin as mcp
from app.modules.oidc.plugin import plugin as oidc
from app.modules.panel_mail.plugin import plugin as panel_mail
from app.modules.platform_accounts.plugin import plugin as platform_accounts
from app.modules.previews.plugin import plugin as previews
from app.modules.public.plugin import plugin as public
from app.modules.reseller.plugins import addons, ai, storage
from app.modules.security.plugin import plugin as security
from app.modules.uptime.plugin import plugin as uptime
from app.modules.workspaces.plugin import plugin as workspaces
from app.plugins import TetraPlugin, registry

# The order is the order of the old menu and of plugin lists.
INSTALLED: tuple[TetraPlugin, ...] = (
    core, public, auth, dashboard, mail, oidc, domains, account, admin, workspaces, deploys,
    console, platform_accounts, panel_mail, databases, backups, analytics, uptime, errors, cron,
    templates, usage, storage, security, crowdsec, ai, addons, importers, mcp, previews,
)


def load_plugins() -> None:
    registry.clear()
    for plugin in INSTALLED:
        registry.add(plugin)
