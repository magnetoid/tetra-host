import type { Screens } from "../registry"
import { CronSection } from "./cron-section"

export const screens: Screens = {
  project_settings: {
    "cron.cron-jobs": CronSection,
  },
}
