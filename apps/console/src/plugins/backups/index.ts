import type { Screens } from "../registry"
import { AdminScreen } from "./admin-screen"
import { BackupsSection } from "./backups-section"

export const screens: Screens = {
  project_settings: {
    "backups.backups": BackupsSection,
  },
  admin_sections: {
    "backups.backups": AdminScreen,
  },
}
