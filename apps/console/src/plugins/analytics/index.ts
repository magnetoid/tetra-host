import { later } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  project_tabs: {
    "analytics.analytics": later("Analytics", "Visitors, top pages and where visitors come from."),
  },
  overview_cards: {
    "analytics.visitors": later("Visitors", "Visitors in the last 7 days."),
  },
}
