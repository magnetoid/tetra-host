import { later, laterPage } from "@/components/shell/later"

import type { Screens } from "../registry"
import { PluginsScreen } from "./plugins-screen"
import { SettingsHome } from "./settings-home"

export const screens: Screens = {
  menu: {
    "core.projects": laterPage("Projects", "Your projects", "Every project and what is live."),
    "core.activity": laterPage("Activity", "What happened, and who did it", "Everything that happened in your projects, and who did it."),
    "core.settings": SettingsHome,
  },
  project_tabs: {
    "core.overview": later("Overview", "What is live now and what it runs on."),
    "core.deployments": later("Deployments", "Every version, with its steps and log."),
    "core.logs": later("Logs", "Live output from your app, with search and a filter for errors."),
    "core.variables": later("Variables", "Secrets and settings your app reads, one set for each environment."),
    "core.settings": later("Settings", "How this project is built and checked."),
  },
  project_settings: {
    "core.general": later("General", "The project's name."),
    "core.git": later("Git", "The repository and branch to deploy."),
    "core.build": later("Build", "The commands that build and start your app."),
    "core.health-check": later("Health check", "The page a new version must answer before it goes live."),
  },
  team_settings: {
    "core.general": later("General", "Your team's name and defaults."),
    "core.members": later("Members", "Invite people and choose what they can do."),
    "core.plugins": PluginsScreen,
  },
  new_items: {
    "core.project": later("Project from Git", "Connect a repository, and every push is deployed."),
  },
}
