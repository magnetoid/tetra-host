import { Activity, Blocks, Building2, FolderKanban, LayoutDashboard, ScrollText, Settings, UserCog } from "lucide-react"

import type { Screens } from "../registry"
import { ActivityScreen } from "./activity-screen"
import { AppLogsScreen } from "./app-logs-screen"
import { AppOverviewScreen } from "./app-overview-screen"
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
import { AccountsScreen } from "./platform/accounts-screen"
import { AdminsScreen } from "./platform/admins-screen"
import { AuditScreen } from "./platform/audit-screen"
import { PlatformOverviewScreen } from "./platform/overview-screen"
import { PlatformPluginsScreen } from "./platform-plugins-screen"
import { PluginsScreen } from "./plugins-screen"
import { ProjectsScreen } from "./projects-screen"
import { ProfileScreen } from "./profile-screen"
import { ProjectActivityScreen } from "./project-activity-screen"
import { RemoveSection } from "./remove-section"
import { AppSettingsHome, ProjectSettingsHome, SettingsHome } from "./settings-home"
import { TeamGeneral } from "./team-general"
import { VariablesScreen } from "./variables-screen"
import { VolumesSection } from "./volumes-section"

export const icons = {
  "core.projects": FolderKanban, "core.activity": Activity, "core.settings": Settings,
  "core.overview": LayoutDashboard, "core.accounts": Building2, "core.admins": UserCog, "core.audit-log": ScrollText, "core.plugins": Blocks,
}

export const screens: Screens = {
  menu: {
    "core.projects": ProjectsScreen,
    "core.activity": ActivityScreen,
    "core.settings": SettingsHome,
  },
  project_tabs: {
    "core.overview": OverviewScreen,
    "core.activity": ProjectActivityScreen,
    "core.settings": ProjectSettingsHome,
  },
  overview_cards: {
    "core.logs": LogsCard,
  },
  project_settings: {
    "core.general": GeneralSection,
  },
  app_tabs: {
    "core.overview": AppOverviewScreen,
    "core.deployments": DeploymentsScreen,
    "core.logs": AppLogsScreen,
    "core.variables": VariablesScreen,
    "core.settings": AppSettingsHome,
  },
  app_settings: {
    "core.git": GitSection,
    "core.build": BuildSection,
    "core.health-check": HealthCheckSection,
    "core.volumes": VolumesSection,
    "core.remove": RemoveSection,
  },
  team_settings: {
    "core.general": TeamGeneral,
    "core.members": MembersScreen,
    "core.notifications": NotificationsScreen,
    "core.plugins": PluginsScreen,
  },
  admin_sections: {
    "core.overview": PlatformOverviewScreen,
    "core.accounts": AccountsScreen,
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
