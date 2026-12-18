import { later } from "@/components/shell/later"

import type { Screens } from "../registry"
import { BackupsSection } from "./backups-section"
import { DatabasePage } from "./database-page"

export const screens: Screens = {
  service_pages: {
    "databases.databases": DatabasePage,
  },
  project_settings: {
    "databases.backups": BackupsSection,
  },
  new_items: {
    "databases.database": later("Database", "Add Postgres, MySQL, MariaDB or Redis to a project.", "/databases"),
  },
}
