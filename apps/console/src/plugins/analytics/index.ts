import { later } from "@/components/shell/later"

import type { Screens } from "../registry"
import { VisitorsCard } from "./visitors-card"

export const screens: Screens = {
  project_tabs: {
    "analytics.analytics": later("Analytics", "Visitors, top pages and where visitors come from.", "/projects"),
  },
  overview_cards: {
    "analytics.visitors": VisitorsCard,
  },
}
