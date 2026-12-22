import type { Screens } from "../registry"
import { CronSection } from "./cron-section"
import { TeamJobs } from "./team-jobs"

export const screens: Screens = {
  project_settings: {
    "cron.cron-jobs": CronSection,
  },
  team_settings: {
    "cron.cron-jobs": TeamJobs,
  },
}
