from fastapi import FastAPI

from app.modules.core.routes import router
from app.plugins import Contributes, Item, PluginMeta


class CorePlugin:
    """The panel itself. It declares its screens the same way as any other plugin."""

    meta = PluginMeta(
        "core", "Core", "Projects, deployments, settings and plugins",
        core=True,
        contributes=Contributes(
            menu=(
                Item("core.projects", "Projects", 10),
                Item("core.activity", "Activity", 30),
                Item("core.settings", "Settings", 50),
            ),
            project_tabs=(
                Item("core.overview", "Overview", 10),
                Item("core.deployments", "Deployments", 20),
                Item("core.activity", "Activity", 30),
                Item("core.variables", "Variables", 60),
                Item("core.settings", "Settings", 70),
            ),
            overview_cards=(Item("core.logs", "Latest log lines", 35),),
            project_settings=(
                Item("core.general", "General", 10),
                Item("core.git", "Git", 20, for_git_apps=True),
                Item("core.build", "Build", 30, for_git_apps=True),
                Item("core.health-check", "Health check", 40, for_git_apps=True),
                Item("core.volumes", "Volumes", 45),
            ),
            app_tabs=(
                Item("core.deployments", "Deployments", 20, for_git_apps=True),
                Item("core.variables", "Variables", 50),
                Item("core.settings", "Settings", 60),
            ),
            app_settings=(
                Item("core.git", "Git", 20, for_git_apps=True),
                Item("core.build", "Build", 30, for_git_apps=True),
                Item("core.health-check", "Health check", 40, for_git_apps=True),
                Item("core.volumes", "Volumes", 45),
            ),
            team_settings=(
                Item("core.general", "General", 10),
                Item("core.members", "Members", 20),
                Item("core.plugins", "Plugins", 30),
                Item("core.notifications", "Notifications", 40),
            ),
            admin_sections=(
                Item("core.overview", "Overview", 10),
                Item("core.teams", "Teams", 20),
                Item("core.admins", "Admins", 30),
                Item("core.audit-log", "Audit log", 60),
                Item("core.plugins", "Plugins", 90),
            ),
            account_sections=(Item("core.profile", "Your profile", 10),),
            new_items=(
                Item("core.project", "Project from Git", 10, "Connect a repository and deploy it"),
            ),
        ),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(router)
