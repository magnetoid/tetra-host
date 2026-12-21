import type { Screens } from "../registry"
import { UptimeCard } from "./uptime-card"
import { UptimeSection } from "./uptime-section"

export const screens: Screens = {
  overview_cards: {
    "uptime.uptime": UptimeCard,
  },
  project_settings: {
    "uptime.alerts": UptimeSection,
  },
}
