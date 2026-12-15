import { later, laterPage } from "@/components/shell/later"

import type { Screens } from "../registry"
import { BuildSection } from "./build-section"
import { DeploymentsScreen } from "./deployments-screen"
import { GeneralSection } from "./general-section"
import { GitSection } from "./git-section"
import { HealthCheckSection } from "./health-check-section"
import { OverviewScreen } from "./overview-screen"
import { PlatformPluginsScreen } from "./platform-plugins-screen"
import { PluginsScreen } from "./plugins-screen"
import { ProjectsScreen } from "./projects-screen"
import { ProjectSettingsHome, SettingsHome } from "./settings-home"

export const screens: Screens = {
  menu: {
    "core.projects": ProjectsScreen,
    "core.activity": laterPage("Activity", "What happened, and who did it", "Everything that happened in your projects, and who did it."),
    "core.settings": SettingsHome,
  },
  project_tabs: {
    "core.overview": OverviewScreen,
    "core.deployments": DeploymentsScreen,
    "core.logs": later("Logs", "Live output from your app, with search and a filter for errors."),
    "core.variables": later("Variables", "Secrets and settings your app reads, one set for each environment."),
    "core.settings": ProjectSettingsHome,
  },
  project_settings: {
    "core.general": GeneralSection,
    "core.git": GitSection,
    "core.build": BuildSection,
    "core.health-check": HealthCheckSection,
  },
  team_settings: {
    "core.general": later("General", "Your team's name and defaults."),
    "core.members": later("Members", "Invite people and choose what they can do."),
    "core.plugins": PluginsScreen,
  },
  admin_sections: {
    "core.plugins": PlatformPluginsScreen,
  },
  new_items: {
    "core.project": later("Project from Git", "Connect a repository, and every push is deployed."),
  },
}
