import { GitBranch } from "lucide-react"

import type { Screens } from "../registry"
import { AppConnection } from "./app-connection"
import { PlatformScreen } from "./platform-screen"
import { isReady, RepositoriesScreen } from "./repositories-screen"
import { TeamScreen } from "./team-screen"

export const icons = { "github.github": GitBranch }

export const screens: Screens = {
  git_sources: { "github.repositories": { isReady, Screen: RepositoriesScreen } },
  git_settings: { "github.app": AppConnection },
  team_settings: { "github.github": TeamScreen },
  admin_sections: { "github.github": PlatformScreen },
}
