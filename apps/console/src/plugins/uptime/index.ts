import { later } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  overview_cards: {
    "uptime.uptime": later("Uptime", "Whether the site answers."),
  },
  project_settings: {
    "uptime.alerts": later("Alerts", "Who hears about it when the site is down."),
  },
}
