"""The panel itself. It declares its screens the same way as any other plugin."""

from app.models.admin import ROLE_PLATFORM_ADMIN
from app.modules.core.api import router
from app.plugins import Contributes, Item, Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "core", "Core", "Projects, deployments, settings and plugins",
        core=True,
        contributes=Contributes(
            menu=(
                Item("core.projects", "Projects", 10, for_limited="any"),
                Item("core.activity", "Activity", 30),
                Item("core.settings", "Settings", 50),
            ),
            project_tabs=(
                Item("core.overview", "Overview", 10, for_limited="look"),
                Item("core.activity", "Activity", 30),
                Item("core.settings", "Settings", 70),
            ),
            overview_cards=(Item("core.logs", "Latest log lines", 35, for_limited="look"),),
            project_settings=(
                Item("core.general", "General", 10),
            ),
            app_tabs=(
                Item("core.overview", "Overview", 10, for_limited="look"),
                Item("core.deployments", "Deployments", 20, for_git_apps=True, for_limited="look"),
                Item("core.logs", "Logs", 30, for_limited="look"),
                Item("core.variables", "Variables", 50, for_limited="look"),
                Item("core.settings", "Settings", 60),
            ),
            app_settings=(
                Item("core.git", "Git", 20, for_git_apps=True),
                Item("core.build", "Build", 30, for_git_apps=True),
                Item("core.health-check", "Health check", 40, for_git_apps=True),
                Item("core.volumes", "Volumes", 45),
                Item("core.remove", "Remove", 90),
            ),
            team_settings=(
                Item("core.general", "General", 10),
                Item("core.members", "Members", 20),
                Item("core.plugins", "Plugins", 30, roles=(ROLE_PLATFORM_ADMIN,)),
                Item("core.notifications", "Notifications", 40),
            ),
            admin_sections=(
                Item("core.overview", "Overview", 10),
                Item("core.accounts", "Accounts", 20),
                Item("core.admins", "Admins", 30),
                Item("core.audit-log", "Audit log", 60),
                Item("core.plugins", "Plugins", 90),
            ),
            account_sections=(Item("core.profile", "Your profile", 10, for_limited="any"),),
            new_items=(
                Item("core.project", "Project from Git", 10, "Connect a repository and deploy it", in_project="App from Git"),
            ),
        ),
    ),
    router,
)
