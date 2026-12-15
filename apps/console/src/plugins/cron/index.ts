import { later } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  project_settings: {
    "cron.cron-jobs": later("Cron jobs", "Tasks that run on a schedule."),
  },
}
