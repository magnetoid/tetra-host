import { later } from "@/components/shell/later"

import type { Screens } from "../registry"
import { UptimeCard } from "./uptime-card"

export const screens: Screens = {
  overview_cards: {
    "uptime.uptime": UptimeCard,
  },
  project_settings: {
    "uptime.alerts": later("Alerts", "Who hears about it when the site is down."),
  },
}
