import { later } from "@/components/shell/later"

import type { Screens } from "../registry"
import { BackupsSection } from "./backups-section"

export const screens: Screens = {
  project_settings: {
    "databases.backups": BackupsSection,
  },
  new_items: {
    "databases.database": later("Database", "Add Postgres, MySQL, MariaDB or Redis to a project.", "/databases"),
  },
}
