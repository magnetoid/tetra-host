import { Gauge, Layers, Sparkles } from "lucide-react"

import type { Screens } from "../registry"
import { CreditsScreen } from "./credits-screen"
import { PlansScreen } from "./plans-screen"
import { projectNumbers } from "./project-numbers"
import { UsagePage } from "./usage-page"
import { UseCard } from "./use-card"

export const icons = { "usage.usage": Gauge, "usage.plans": Layers, "usage.ai-credits": Sparkles }

export const screens: Screens = {
  menu: {
    "usage.usage": UsagePage,
  },
  use_cards: {
    "usage.usage": UseCard,
  },
  project_numbers: {
    "usage.memory": projectNumbers,
  },
  admin_sections: {
    "usage.plans": PlansScreen,
    "usage.ai-credits": CreditsScreen,
  },
}
