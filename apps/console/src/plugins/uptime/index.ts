import type { Screens } from "../registry"
import { AlertsSection } from "./alerts-section"
import { UptimeCard } from "./uptime-card"

export const screens: Screens = {
  overview_cards: {
    "uptime.uptime": UptimeCard,
  },
  project_settings: {
    "uptime.alerts": AlertsSection,
  },
}
