import { Activity, FolderKanban, Settings } from "lucide-react"


import type { Screens } from "../registry"
import { ActivityScreen } from "./activity-screen"
import { BuildSection } from "./build-section"
import { DeploymentsScreen } from "./deployments-screen"
import { GeneralSection } from "./general-section"
import { GitSection } from "./git-section"
import { HealthCheckSection } from "./health-check-section"
import { LogsCard } from "./logs-card"
import { MembersScreen } from "./members-screen"
import { NotificationsScreen } from "./notifications-screen"
import { NewProjectScreen } from "./new-project-screen"
import { OverviewScreen } from "./overview-screen"
import { AdminsScreen } from "./platform/admins-screen"
import { AuditScreen } from "./platform/audit-screen"
import { PlatformOverviewScreen } from "./platform/overview-screen"
import { TeamsScreen } from "./platform/teams-screen"
import { PlatformPluginsScreen } from "./platform-plugins-screen"
import { PluginsScreen } from "./plugins-screen"
import { ProjectsScreen } from "./projects-screen"
import { ProfileScreen } from "./profile-screen"
import { ProjectActivityScreen } from "./project-activity-screen"
import { AppSettingsHome, ProjectSettingsHome, SettingsHome } from "./settings-home"
import { TeamGeneral } from "./team-general"
import { VariablesScreen } from "./variables-screen"
import { VolumesSection } from "./volumes-section"

export const icons = { "core.projects": FolderKanban, "core.activity": Activity, "core.settings": Settings }

export const screens: Screens = {
  menu: {
    "core.projects": ProjectsScreen,
    "core.activity": ActivityScreen,
    "core.settings": SettingsHome,
  },
  project_tabs: {
    "core.overview": OverviewScreen,
    "core.deployments": DeploymentsScreen,
    "core.activity": ProjectActivityScreen,
    "core.variables": VariablesScreen,
    "core.settings": ProjectSettingsHome,
  },
  overview_cards: {
    "core.logs": LogsCard,
  },
  project_settings: {
    "core.general": GeneralSection,
    "core.git": GitSection,
    "core.build": BuildSection,
    "core.health-check": HealthCheckSection,
    "core.volumes": VolumesSection,
  },
  app_tabs: {
    "core.deployments": DeploymentsScreen,
    "core.variables": VariablesScreen,
    "core.settings": AppSettingsHome,
  },
  app_settings: {
    "core.git": GitSection,
    "core.build": BuildSection,
    "core.health-check": HealthCheckSection,
    "core.volumes": VolumesSection,
  },
  team_settings: {
    "core.general": TeamGeneral,
    "core.members": MembersScreen,
    "core.notifications": NotificationsScreen,
    "core.plugins": PluginsScreen,
  },
  admin_sections: {
    "core.overview": PlatformOverviewScreen,
    "core.teams": TeamsScreen,
    "core.admins": AdminsScreen,
    "core.audit-log": AuditScreen,
    "core.plugins": PlatformPluginsScreen,
  },
  account_sections: {
    "core.profile": ProfileScreen,
  },
  new_items: {
    "core.project": NewProjectScreen,
  },
}
