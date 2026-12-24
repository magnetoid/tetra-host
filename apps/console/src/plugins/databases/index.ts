import type { Screens } from "../registry"
import { BackupsSection } from "./backups-section"
import { DatabasePage } from "./database-page"
import { NewDatabase } from "./new-database"

export const screens: Screens = {
  service_pages: {
    "databases.databases": DatabasePage,
  },
  project_settings: {
    "databases.schedule": BackupsSection,
  },
  new_items: {
    "databases.database": NewDatabase,
  },
}
