import { ChartLine } from "lucide-react"

import type { Screens } from "../registry"
import { AnalyticsPage } from "./analytics-page"
import { AnalyticsTab } from "./analytics-tab"
import { projectNumbers } from "./project-numbers"
import { VisitorsCard } from "./visitors-card"

export const icons = { "analytics.analytics": ChartLine }

export const screens: Screens = {
  menu: {
    "analytics.analytics": AnalyticsPage,
  },
  project_tabs: {
    "analytics.analytics": AnalyticsTab,
  },
  overview_cards: {
    "analytics.visitors": VisitorsCard,
  },
  project_numbers: {
    "analytics.visitors": projectNumbers,
  },
}
