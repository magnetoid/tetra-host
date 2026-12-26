import { Archive } from "lucide-react"

import type { Screens } from "../registry"
import { AdminScreen } from "./admin-screen"
import { AppBackups } from "./app-backups"
import { BackupsSection } from "./backups-section"

export const icons = { "backups.backups": Archive }

export const screens: Screens = {
  project_settings: {
    "backups.backups": BackupsSection,
  },
  app_settings: {
    "backups.backups": AppBackups,
  },
  admin_sections: {
    "backups.backups": AdminScreen,
  },
}
