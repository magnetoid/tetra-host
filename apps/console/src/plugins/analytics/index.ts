import type { Screens } from "../registry"
import { AnalyticsTab } from "./analytics-tab"
import { VisitorsCard } from "./visitors-card"

export const screens: Screens = {
  project_tabs: {
    "analytics.analytics": AnalyticsTab,
  },
  overview_cards: {
    "analytics.visitors": VisitorsCard,
  },
}
