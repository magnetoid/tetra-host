import { later, laterPage } from "@/components/shell/later"

import type { Screens } from "../registry"
import { BuildSection } from "./build-section"
import { DeploymentsScreen } from "./deployments-screen"
import { GeneralSection } from "./general-section"
import { GitSection } from "./git-section"
import { HealthCheckSection } from "./health-check-section"
import { LogsScreen } from "./logs-screen"
import { NewProjectScreen } from "./new-project-screen"
import { OverviewScreen } from "./overview-screen"
import { PlatformPluginsScreen } from "./platform-plugins-screen"
import { PluginsScreen } from "./plugins-screen"
import { ProjectsScreen } from "./projects-screen"
import { ProjectSettingsHome, SettingsHome } from "./settings-home"
import { VariablesScreen } from "./variables-screen"
import { VolumesSection } from "./volumes-section"

export const screens: Screens = {
  menu: {
    "core.projects": ProjectsScreen,
    "core.activity": laterPage("Activity", "What happened, and who did it", "Everything that happened in your projects, and who did it.", "/deploys"),
    "core.settings": SettingsHome,
  },
  project_tabs: {
    "core.overview": OverviewScreen,
    "core.deployments": DeploymentsScreen,
    "core.logs": LogsScreen,
    "core.variables": VariablesScreen,
    "core.settings": ProjectSettingsHome,
  },
  project_settings: {
    "core.general": GeneralSection,
    "core.git": GitSection,
    "core.build": BuildSection,
    "core.health-check": HealthCheckSection,
    "core.volumes": VolumesSection,
  },
  team_settings: {
    "core.general": later("General", "Your team's name and defaults.", "/account"),
    "core.members": later("Members", "Invite people and choose what they can do.", "/team"),
    "core.plugins": PluginsScreen,
  },
  admin_sections: {
    "core.plugins": PlatformPluginsScreen,
  },
  new_items: {
    "core.project": NewProjectScreen,
  },
}
